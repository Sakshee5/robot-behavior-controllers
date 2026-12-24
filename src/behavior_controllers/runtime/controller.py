"""A single serialized event loop. Producers write immutable observations only."""

import logging
from collections import OrderedDict
from contextlib import ExitStack
from pathlib import Path
from tempfile import gettempdir
from time import monotonic, sleep, time

from behavior_adapter.schemas.validation import validate_payload
from filelock import FileLock, Timeout

from ..scheduling.sleep import SleepPolicy
from ..schema.lifecycle import BehaviorFailure, Health, Phase
from ..schema.lifecycle import FailureCategory as Category
from ..schema.triggers import EXPLICIT
from .behavior_context import BehaviorContext
from .behavior_run import BehaviorRun
from .events import EventDispatcher
from .handler import BehaviorHandler
from .lifecycle import abort_exit, advance, check_preconditions, work
from .requests import Authority, Requests
from .resource_manager import ResourceManager
from .rest import RestControl


class Runtime:
    advance = staticmethod(advance)

    def __init__(self, plan, model_factory=None, *, clock=monotonic, wall_clock=time, data_dir=None, max_depth=16):
        self.plan = plan
        self.model_factory = model_factory
        self.clock = clock
        self.stack = ExitStack()
        self.sessions = {}
        self.resources = ResourceManager(clock)
        self.requests = Requests(self)
        self.max_depth = max_depth
        self.health = Health.READY
        self.events = EventDispatcher(self)
        self.active = {}
        self.history = OrderedDict()
        self.ready = False
        self.fault = None
        self.closing = False
        self.rest = RestControl(self)
        self.sleep = SleepPolicy(plan.sleep, clock, wall_clock)
        self.wall_clock = wall_clock
        self.data_dir = data_dir
        self.notices = []

    @property
    def action_block_reason(self):
        """Without a rest controller the mode stays awake for the whole session."""
        if not self.ready:
            return "controller_unavailable"
        if self.rest.mode != "awake":
            return "robot_resting"
        return None

    @property
    def can_trigger_actions(self):
        """Launch, cleanup children and wake itself do not need this permission."""
        return self.action_block_reason is None

    def _read_state(self):
        provider, stream = self.plan.state_stream
        try:
            return self.sessions[provider].latest(stream)[1]
        except (OSError, RuntimeError, ValueError) as exc:
            raise BehaviorFailure("state_unavailable", str(exc) or "Robot state unavailable",
                                  category=Category.DEPENDENCY) from exc

    def check_action_state(self, run):
        if run.entry.requires_state and not run.in_exit:
            self._read_state()

    def action_status(self, include_pose):
        """Report transient telemetry loss without stopping independent services."""
        status = dict(ready=self.ready, health=self.health, fault=self.fault, state=None, blocked_actions=[])
        if not self.plan.state_stream or self.plan.state_stream[0] not in self.sessions:
            return status
        dependent = [name for name, entry in self.plan.entries.items()
                     if entry.requires_state and EXPLICIT in entry.spec.activation.triggers]
        if include_pose or dependent:
            try:
                sample = self._read_state()
                if include_pose:
                    status["state"] = sample
            except BehaviorFailure as exc:
                if not dependent:
                    raise
                status["blocked_actions"] = dependent
                if self.ready:
                    status.update(health=Health.DEGRADED, fault=str(exc))
        return status

    def __enter__(self):
        lock = FileLock(str(Path(gettempdir()) / f"robot-profile-{self.plan.robot}.lock"), timeout=0)
        try:
            self.stack.enter_context(lock)
        except Timeout:
            raise RuntimeError(f"profile_already_active: {self.plan.robot}") from None
        try:
            for key in sorted(self.plan.required_providers):
                provider = self.plan.providers[key]
                if provider.describe() != self.plan.manifests[key]:
                    raise RuntimeError(f"{key}: inventory changed after validation")
                try:
                    self.sessions[key] = self.stack.enter_context(provider.open())
                except Exception as exc:
                    raise RuntimeError(f"{self.plan.robot} -> {key}: {exc}") from exc
            self.rest.configure()
            for entry in self.plan.entries.values():
                if self.rest.booting_asleep:
                    break
                for check in entry.spec.dependencies.streams:
                    provider = entry.bindings[check.name].provider
                    try:
                        self.sessions[provider].latest(check.name)
                    except Exception as exc:
                        # Action telemetry is checked again per motion. Its temporary
                        # absence must not prevent independent services from booting.
                        if ((provider, check.name) == self.plan.state_stream
                                and self.plan.manifests[provider]["streams"][check.name].get("required_for_actions")
                                and isinstance(exc, (OSError, RuntimeError, ValueError))):
                            continue
                        raise RuntimeError(f"{entry.spec.name} -> {check.name}: {exc}") from exc
            for name in self.plan.order:
                spec = self.plan.entries[name].spec
                if spec.launch:
                    receipt = self.spawn(name, {}, "launch").receipt()
                    deadline = monotonic() + spec.timeouts.ready_s
                    while True:
                        self.tick()
                        run = self.by_name(name)
                        if run is None:
                            raise RuntimeError(f"{name}: {self.get(receipt['run_id'])}")
                        if run.phase == Phase.RUNNING and (run.paused or run.handler.ready()):
                            break
                        if monotonic() >= deadline:
                            raise RuntimeError(f"{name}: startup readiness timeout")
                        sleep(0.01)
            if self.fault:
                raise RuntimeError(self.fault)
            self.ready = True
            if self.rest.booting_asleep:
                self.tick()
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.closing = True
        self.ready = False
        self.requests.dispatch()
        try:
            # Keep launch workers available until dependent exit routines finish.
            for run in reversed(list(self.active.values())):
                if run.parent or run.phase == Phase.TERMINATED:
                    continue
                run.cancel("shutdown")
                deadline = monotonic() + run.spec.timeouts.cleanup_s + run.spec.timeouts.recovery_s
                while run.phase != Phase.TERMINATED:
                    self.advance(run)
                    if run.phase == Phase.TERMINATED:
                        break
                    if monotonic() >= deadline:
                        abort_exit(run, "shutdown_timeout")
                        break
                    sleep(0.01)
        finally:
            self.stack.close()
            self.sessions.clear()

    def fault_run(self, run, health=Health.FAULTED):
        self.ready = False
        if not self.fault or health == Health.ASSISTANCE_REQUIRED:
            self.health = health
            self.fault = f"{run.name}: {run.fields['reason']}"
            if run.fields["reason"] != "shutdown":
                logging.getLogger(__name__).error("%s (%s)", self.fault, run.fields.get("detail", health.value))

    def by_name(self, name):
        return next((r for r in self.active.values() if r.name == name), None)

    def ready_producer(self, name):
        worker = self.by_name(name)
        if worker is not None and not worker.paused and worker.phase in (Phase.RUNNING, Phase.SUSPENDED):
            try:
                if worker.handler.ready():
                    return worker.handler
            except Exception as exc:
                raise BehaviorFailure("dependency_failed", f"{name}: {exc}", category=Category.DEPENDENCY) from exc
        raise BehaviorFailure("dependency_failed", name, category=Category.DEPENDENCY)

    def get(self, run_id):
        if run_id in self.active:
            return self.active[run_id].receipt()
        return self.history[run_id]

    def cancel(self, run_id, *, by="api", authority=Authority.EXPLICIT, reason="cancelled"):
        if run_id not in self.active:
            return self.get(run_id)
        run = self.active[run_id]
        if run.spec.launch or run.parent:
            raise ValueError("Cancel the root run or stop the profile for launch services")
        if run is self.rest.run:
            return self.rest.wake()
        run.cancel(reason, by=by, authority=authority)
        self.advance(run)
        return run.receipt()

    def start(self, name, arguments=None, *, source="api"):
        if name not in self.plan.entries or EXPLICIT not in self.plan.entries[name].spec.activation.triggers:
            raise ValueError(f"Unavailable explicit behavior: {name}")
        # A request made during wake must not become valid just because
        # advancing the foreground would complete the transition.
        if self.can_trigger_actions:
            self.sleep.last_activity = self.clock()
        yielding = self._advance_foreground() if self.can_trigger_actions else []
        if not self.ready:
            raise RuntimeError(self.fault or "Profile not running")
        run = self.spawn(name, {} if arguments is None else arguments, "explicit",
                         origin={"origin": source, "authority": Authority.EXPLICIT})
        self._dispatch_background(yielding)
        return run.receipt()

    def spawn(self, name, arguments, trigger, parent=None, event_path=(), origin=None):
        run = BehaviorRun(self, self.plan.entries[name], arguments, trigger, parent)
        run.origin = origin if origin is not None else {}
        if parent:
            run.origin.update(origin=parent.origin["origin"], authority=parent.authority, initiated_by=parent.name)
        else:
            run.origin.setdefault("origin", trigger)
            run.origin.setdefault("authority", Authority.EXPLICIT if trigger == "explicit" else Authority.AUTOMATIC)
        run.event_path = (*(parent.event_path if parent else event_path), name)
        if parent:
            parent.child_ids.append(run.id)
            parent.children[run.id] = run
        try:
            if run.depth > self.max_depth:
                raise BehaviorFailure("max_depth_exceeded")
            if not parent and not run.spec.launch and (reason := self.action_block_reason):
                raise BehaviorFailure(reason)
            run.paused = self.rest.starts_paused(run)
            run.arguments = validate_payload(run.spec.interface.arguments, arguments, defaults=True)
            self.check_action_state(run)
            run.handler = (run.spec.execution.handler or BehaviorHandler)(BehaviorContext(self, run), run.spec)
            run.key = run.handler.prepare(run.arguments)
            check_preconditions(run, "validation")
        except Exception as exc:  # noqa: BLE001 - convert errors from user handlers into receipts
            invalid = isinstance(exc, (TypeError, ValueError))
            run.fail(exc, Category.VALIDATION if invalid else Category.PRECONDITION)
            self.complete(run)
            return run
        if run.authority == Authority.EXPLICIT:
            self.sleep.activity()
        if not parent and run.spec.concurrency.policy == "reuse":
            for previous in self.active.values():
                if (
                    not previous.parent
                    and previous.name == name
                    and previous.authority == run.authority
                    and previous.key == run.key
                    and previous.live
                ):
                    previous.record("reuse")
                    return previous
        self.active[run.id] = run
        run.category = Category.RESOURCE
        run.driver = work(run)
        self.advance(run)
        return run

    def admit(self, run):
        """Earlier queued requests retain their place. A child never adopts a peer's run."""
        peers = []
        for other in self.active.values():
            if other is run:
                break
            if other.name == run.name:
                peers.append(other)
        if len(peers) < run.spec.concurrency.max_instances:
            return self.rest.admit(run)
        if run.authority != Authority.BACKGROUND and not run.parent and peers[0].authority == Authority.BACKGROUND:
            peers[0].cancel("interrupted", by=run.name, authority=run.authority)
            return False
        policy = run.spec.concurrency.policy
        if policy == "replace" and run.authority == Authority.EXPLICIT and not run.parent and not peers[0].parent:
            peers[0].cancel("replaced", by=run.name, authority=run.authority)
            return False
        if policy == "queue":
            return False
        raise BehaviorFailure("already_running", peers[0].id)

    def tick(self):
        yielding = self._advance_foreground()
        self._dispatch_background(yielding)

    def _advance_foreground(self):
        if self.sleep.window.enabled and any(r.authority == Authority.EXPLICIT and r is not self.rest.run for r in self.active.values()):
            self.sleep.activity()
        for run in list(self.active.values()):
            if run.parent is None and not run.paused:
                self.advance(run)
        yielding = self.events.dispatch() if self.ready else []
        self.requests.dispatch()
        return yielding

    def _dispatch_background(self, yielding):
        if self.can_trigger_actions:
            self.resources.dispatch_optional(self.active.values())
        self.events.dispatch_yielding(yielding)

    def complete(self, run):
        self.resources.cancel_preparation(run)
        if run.acquired:
            try:
                self.resources.release(run)
            except BehaviorFailure as exc:
                run.fail(exc, Category.CLEANUP)
                self.fault_run(run, Health.ASSISTANCE_REQUIRED)
        if run.spec.launch:
            self.fault_run(run)
        self.rest.release(run)
        self.active.pop(run.id, None)
        if run.parent:
            run.parent.children.pop(run.id, None)
        run.transition(Phase.TERMINATED)
        run.record(run.fields["reason"])
        self.history[run.id] = run.receipt()
        if len(self.history) > 128:
            self.history.popitem(last=False)
