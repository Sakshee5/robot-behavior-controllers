"""Exclusive rest transitions. Coordinate provider sessions and declared launch-service policies."""
from concurrent.futures import Future, ThreadPoolExecutor

from ..schema.lifecycle import BehaviorFailure, Phase


class RestControl:
    def __init__(self, runtime):
        self.runtime = runtime
        self.mode = "awake"
        self.run = None
        self.transition = None
        self.booting_asleep = False

    def configure(self):
        rt = self.runtime
        if rt.plan.rest_controller is None:
            return
        for key, session in rt.sessions.items():
            if not all(callable(getattr(session, name, None)) for name in ("set_rest", "adopt_rest")):
                raise RuntimeError(f"Rest requires provider {key} to implement set_rest() and adopt_rest()")
        self.pool = rt.stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="rest"))
        # Adopt every session before polling streams, even if the first is asleep.
        adopted = [session.adopt_rest() for session in rt.sessions.values()]
        self.booting_asleep = any(adopted) or rt.sleep.due()
        if self.booting_asleep and not rt.plan.supports_scheduled_rest():
            raise RuntimeError("Cannot adopt sleeping devices without an active service to trigger rest")

    @staticmethod
    def pausable(run):
        return run.spec.launch and not run.spec.execution.continue_during_rest

    def starts_paused(self, run):
        return self.booting_asleep and self.pausable(run)

    def workers(self):
        return [r for r in self.runtime.active.values() if self.pausable(r)]

    def admit(self, run):
        if not run.spec.execution.controls_rest:
            return True
        if self.run is None:
            self.run = run
            self.mode = "entering_rest"
        others = [r for r in self.runtime.active.values() if not r.parent and not r.spec.launch and r is not run]
        for other in others:
            other.cancel("interrupted")
        return not others

    def before_setup(self, run):
        if run is self.run:
            yield from self.suspend()

    def before_execution(self, run):
        if run is self.run:
            self.runtime.sleep.begin_rest()
            self.mode = "asleep"

    def before_cleanup(self, run):
        if run is self.run:
            self.mode = "waking"
            # A wake may arrive while the SDK is still closing devices.
            if self.transition is not None:
                yield from self.wait_device()

    def after_cleanup(self, run):
        if run is self.run:
            yield from self.resume()

    def suspend(self):
        # Pause polling before closing drivers. Do not interpret deliberate silence as a stale scene.
        stopping = []
        for worker in self.workers():
            worker.inbox.clear()
            if not worker.paused:
                worker.paused = True
                stopping.append(worker.handler)
                worker.record("paused")
        self.booting_asleep = False
        self.transition = self.pool.submit(self.stop_workers, stopping)
        yield from self.wait_device()

    def stop_workers(self, handlers):
        # Bounded worker joins and device open/close can take seconds. Only
        # paused workers are touched off-loop. Always attempt hardware closure.
        errors = []
        for handler in handlers:
            try:
                pending = handler.close()
                if isinstance(pending, Future):
                    pending.result(timeout=handler.spec.timeouts.cleanup_s)
            except Exception as exc:
                errors.append(str(exc))
        for key, session in self.runtime.sessions.items():
            try:
                session.set_rest(True)
            except Exception as exc:
                errors.append(f"{key}: {exc}")
        if errors:
            raise BehaviorFailure("suspend_failed", ", ".join(errors))

    def wake_sessions(self):
        for key, session in self.runtime.sessions.items():
            try:
                session.set_rest(False)
            except Exception as exc:
                raise BehaviorFailure("wake_failed", f"{key}: {exc}") from exc

    def wait_device(self):
        while not self.transition.done():
            yield
        self.transition.result()

    def resume(self):
        if self.runtime.closing:
            return
        try:
            if self.transition is not None:
                self.transition = self.pool.submit(self.wake_sessions)
                yield from self.wait_device()
                self.transition = None
            yield from self.restart_workers()
        except Exception as exc:
            # A provider or worker may already have reopened sensors.
            try:
                yield from self.suspend()
            except Exception as rollback:
                raise BehaviorFailure("wake_failed", f"{exc}, restoring sleep: {rollback}") from exc
            raise

    def restart_workers(self):
        # Launch runs retain the plan's topological order. Their start hooks
        # initiate asynchronous work, so only declared dependencies need to wait.
        workers = self.workers()
        deadlines = {}
        while workers and not self.runtime.closing:
            if self.runtime.fault or any(w.phase == Phase.TERMINATED for w in workers):
                raise BehaviorFailure("worker_restart_failed", self.runtime.fault)
            pending = set()
            for worker in workers:
                if worker.paused:
                    if worker.entry.services & pending:
                        pending.add(worker.name)
                        continue
                    worker.inbox.clear()
                    worker.paused = False
                    if worker.handler_started:
                        worker.handler.start()
                    worker.record("resumed")
                    deadlines[worker.name] = self.runtime.clock() + worker.spec.timeouts.ready_s
                # Recheck everyone on each tick. A scene can expire while
                # another worker is still connecting.
                if worker.handler_started and worker.handler.ready():
                    if deadlines.pop(worker.name, None) is not None:
                        worker.record("wake_ready")
                    continue
                pending.add(worker.name)
                now = self.runtime.clock()
                deadline = deadlines.setdefault(worker.name, now + worker.spec.timeouts.ready_s)
                if now >= deadline:
                    raise BehaviorFailure("worker_restart_failed", f"{worker.name}: wake readiness timeout")
            if not pending:
                return
            yield

    def release(self, run):
        if run is self.run:
            if self.runtime.fault:
                self.mode = "faulted"
            elif not self.runtime.closing:
                self.mode = "awake"
                if run.cancel_reason:
                    self.runtime.sleep.activity()
            self.run = None

    def wake(self):
        if self.run is None or not self.runtime.ready:
            raise ValueError("Robot is not resting or controller is unavailable")
        self.run.cancel()
        return self.run.receipt()
