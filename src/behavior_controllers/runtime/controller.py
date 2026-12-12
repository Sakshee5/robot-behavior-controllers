"""A single serialized event loop. Producers write immutable observations only."""
from collections import OrderedDict, deque
from contextlib import ExitStack
from pathlib import Path
from tempfile import gettempdir
from time import monotonic, sleep
from uuid import uuid4

from filelock import FileLock, Timeout

from ..behaviors.schema.contract import Failure
from .resources import Board


class Context:
    def __init__(self, runtime, run):
        self.runtime = runtime
        self.run = run
        self.clock = runtime.clock
        self.model_factory = runtime.model_factory

    def event(self, kind):
        self.run.events.append(kind)

    def output(self, name):
        if name not in self.run.entry.dependencies:
            raise ValueError("Undeclared dependency")
        producer = self.runtime.by_name(name)
        if producer is None:
            raise Failure("dependency_failed", name)
        return producer.handler.output

    def latest(self, name):
        return self.runtime.sessions[self.run.entry.ports[name]].latest(name)

    def start(self, name, arguments):
        key = self.run.entry.ports[name]
        claims = self.runtime.plan.manifests[key]["operations"][name]["claims"]
        for resource in claims:
            if self.run not in self.runtime.board.owners.get(resource, {}):
                raise Failure("claim_missing", resource)
        return self.runtime.sessions[key].start(name, arguments)

    @staticmethod
    def finished(handle):
        status = handle.poll()["status"]
        if status not in ("running", "completed"):
            raise Failure("execution_failed", status)
        return status == "completed"


class Run:
    def __init__(self, runtime, entry):
        self.id = uuid4().hex
        self.robot = runtime.plan.robot
        self.entry = entry
        self.name = entry.spec.name
        self.events = deque(["acquiring"], maxlen=64)
        self.handler = entry.spec.handler(Context(runtime, self), entry.spec)

    def receipt(self, status="RUNNING", **fields):
        return dict(robot_id=self.robot, run_id=self.id, name=self.name, status=status,
                    events=list(self.events), **fields)


class Runtime:
    def __init__(self, plan, model_factory, *, clock=monotonic):
        self.plan = plan
        self.model_factory = model_factory
        self.clock = clock
        self.stack = ExitStack()
        self.sessions = {}
        self.board = Board()
        self.active = {}
        self.history = OrderedDict()
        self.ready = False
        self.fault = None

    def __enter__(self):
        lock = FileLock(str(Path(gettempdir()) / f"robot-profile-{self.plan.robot}.lock"), timeout=0)
        try:
            self.stack.enter_context(lock)
        except Timeout:
            raise RuntimeError(f"profile_already_active: {self.plan.robot}") from None
        try:
            required = {key for entry in self.plan.entries.values() for key in entry.ports.values()}
            for key in sorted(required):
                provider = self.plan.providers[key]
                if provider.describe() != self.plan.manifests[key]:
                    raise RuntimeError(f"{key}: inventory changed after validation")
                try:
                    self.sessions[key] = self.stack.enter_context(provider.open())
                except Exception as exc:
                    raise RuntimeError(f"{self.plan.robot} -> {key}: {exc}") from exc
            for entry in self.plan.entries.values():
                for check in entry.spec.startup_dependency_checks:
                    if check.kind == "streams":
                        try:
                            self.sessions[entry.ports[check.name]].latest(check.name)
                        except Exception as exc:
                            raise RuntimeError(f"{entry.spec.name} -> {check.name}: {exc}") from exc
            for name in self.plan.order:
                spec = self.plan.entries[name].spec
                if spec.start == "launch":
                    receipt = self._begin(name, {})
                    deadline = monotonic() + spec.ready_timeout_s
                    while True:
                        self.tick()
                        run = self.by_name(name)
                        if run is None:
                            raise RuntimeError(f"{name}: {self.get(receipt['run_id'])}")
                        if run.handler.ready():
                            break
                        if monotonic() >= deadline:
                            raise RuntimeError(f"{name}: startup readiness timeout")
                        sleep(.01)
            if self.fault:
                raise RuntimeError(self.fault)
            self.ready = True
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.ready = False
        try:
            for run in reversed(list(self.active.values())):
                self._end(run, "cancelled")
        finally:
            self.stack.close()
            self.sessions.clear()

    def by_name(self, name):
        return next((r for r in self.active.values() if r.name == name), None)

    def get(self, run_id):
        if run_id in self.active:
            return self.active[run_id].receipt()
        return self.history[run_id]

    def cancel(self, run_id):
        if run_id not in self.active:
            return self.get(run_id)
        run = self.active[run_id]
        if run.entry.spec.start == "launch":
            raise ValueError("Stop the profile to end a required service")
        return self._end(run, "cancelled")

    def start(self, name, arguments=None):
        if name not in self.plan.entries or self.plan.entries[name].spec.start != "explicit":
            raise ValueError(f"Unavailable explicit behavior: {name}")
        if arguments is not None and not isinstance(arguments, dict):
            raise ValueError("Expected argument object")
        self.tick()
        if not self.ready:
            raise RuntimeError(self.fault or "Profile not running")
        return self._begin(name, arguments or {})

    def _begin(self, name, arguments):
        run = Run(self, self.plan.entries[name])
        try:
            run.key = run.handler.prepare(arguments)
            previous = self.by_name(name)
            if previous:
                if run.entry.spec.reuse and previous.key == run.key:
                    previous.events.append("reuse")
                    return previous.receipt(reused=True)
                raise Failure("already_running", previous.id)
            self.board.acquire(run)
        except Failure as exc:
            return self._end(run, exc.reason, detail=str(exc))
        self.active[run.id] = run
        run.events.append("running")
        try:
            run.handler.start()
            return self._step(run)
        except Exception as exc:
            return self._end(run, getattr(exc, "reason", "execution_failed"), detail=str(exc))

    def _step(self, run):
        try:
            result = run.handler.poll()
        except Exception as exc:
            return self._end(run, getattr(exc, "reason", "execution_failed"), detail=str(exc))
        if result is not None:
            return self._end(run, "completed", result=result)
        return run.receipt()

    def tick(self):
        for run in list(self.active.values()):
            if any(not self.by_name(dep) for dep in run.entry.dependencies):
                self._end(run, "dependency_failed")
            else:
                self._step(run)

    def _end(self, run, reason, **fields):
        if run.id in self.history:
            return self.history[run.id]
        if self.active.pop(run.id, None):
            try:
                run.handler.close()
            except Exception as exc:
                fields.update(cause=reason, cleanup_error=str(exc))
                reason = "cleanup_failed"
            try:
                self.board.release(run)
            except Exception as exc:
                fields.update(cause=reason, return_error=str(exc))
                reason = "resource_return_failed"
            if run.entry.spec.start == "launch" or reason in ("cleanup_failed", "resource_return_failed"):
                self.ready = False
                self.fault = f"{run.name}: {reason}"
        status = "SUCCESS" if reason == "completed" else "FAILED"
        run.events.append(reason)
        self.history[run.id] = run.receipt(status, reason=reason, **fields)
        if len(self.history) > 128:
            self.history.popitem(last=False)
        return self.history[run.id]
