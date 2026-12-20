"""Exclusive rest transitions. Keep the scheduler and controller loop alive."""
from concurrent.futures import ThreadPoolExecutor

from ..schema.lifecycle import BehaviorFailure, Phase


class RestControl:
    def __init__(self, runtime):
        self.runtime = runtime
        self.mode = "awake"
        self.run = None
        self.session = None
        self.transition = None
        self.booting_asleep = False

    def configure(self):
        rt = self.runtime
        if "rest" not in rt.plan.entries:
            return
        if len(rt.sessions) != 1:
            raise RuntimeError("Rest requires one shared device session")
        key, self.session = next(iter(rt.sessions.items()))
        if (not rt.plan.manifests[key].get("rest_control")
                or not all(callable(getattr(self.session, name, None)) for name in ("set_rest", "adopt_rest"))):
            raise RuntimeError(f"Rest requires provider {key} to implement set_rest() and adopt_rest()")
        self.pool = rt.stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="rest"))
        self.booting_asleep = self.session.adopt_rest() or rt.sleep.due()

    def workers(self):
        return [r for r in self.runtime.active.values() if r.spec.launch and r.name != "scheduler"]

    def drain(self, run):
        if self.run is None:
            self.run = run
            self.mode = "entering_rest"
        others = [r for r in self.runtime.active.values() if not r.parent and not r.spec.launch and r is not run]
        for other in others:
            other.cancel("interrupted")
        return not others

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
                handler.close()
            except Exception as exc:
                errors.append(str(exc))
        self.session.set_rest(True)
        if errors:
            raise BehaviorFailure("worker_pause_failed", ", ".join(errors))

    def wait_device(self):
        while not self.transition.done():
            yield
        self.transition.result()

    def resume(self):
        self.mode = "waking"
        if self.transition is not None:
            if self.runtime.closing:
                return
            self.transition = self.pool.submit(self.session.set_rest, False)
            yield from self.wait_device()
            self.transition = None
        workers = self.workers()
        for worker in workers:
            if worker.paused:
                worker.inbox.clear()
                worker.paused = False
                if worker.handler_started:
                    worker.handler.start()
                worker.record("resumed")
        while workers and not self.runtime.closing:
            if self.runtime.fault or any(w.phase == Phase.TERMINATED for w in workers):
                raise BehaviorFailure("worker_restart_failed")
            if all(w.handler_started and w.handler.ready() for w in workers):
                break
            yield

    def release(self, run):
        if run is self.run:
            if not self.runtime.fault and not self.runtime.closing:
                self.mode = "awake"
                if run.cancel_reason:
                    self.runtime.sleep.activity()
            self.run = None

    def wake(self):
        if self.run is None or not self.runtime.ready:
            raise ValueError("Robot is not resting or controller is unavailable")
        self.run.cancel()
        return self.run.receipt()
