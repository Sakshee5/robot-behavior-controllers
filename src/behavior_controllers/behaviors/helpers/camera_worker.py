"""Sample a shared camera off the controller thread and propagate worker failures."""

from threading import Event, Thread

from ...runtime.handler import BehaviorHandler
from ...schema.composition import Condition
from ...schema.lifecycle import BehaviorFailure


class CameraWorker(BehaviorHandler):
    thread = None

    def start(self):
        self.stop = Event()
        self.error = None
        self.thread = Thread(target=self._sample, daemon=True, name=self.ctx.name)
        self.thread.start()

    def _sample(self):
        try:
            model = self.model()
            while not self.stop.is_set():
                stamp, frame = self.ctx.latest("camera.rgb")
                if stamp > self.output.timestamp:
                    self.process(model, stamp, frame)
                self.stop.wait(self.configuration["interval_s"])
        except Exception as exc:  # noqa: BLE001 - report on the controller thread
            self.error = exc

    def ready(self):
        stamp = self.output.timestamp
        return self.error is None and 0 <= self.ctx.clock() - stamp <= self.configuration["max_scene_age_s"]

    @property
    def can_alert(self):
        return self.ctx.accepting_requests and self.ctx.device_mode == "awake"

    def not_stalled(self):
        # Entry precedes start(). The readiness deadline covers the first frame,
        # and poll() reports worker exceptions with their original detail.
        # During wake, RestControl waits for fresh scenes under a readiness
        # deadline. A late frame must not turn a recoverable delay into a fault.
        if self.thread is None or self.error is not None or self.ctx.device_mode == "waking":
            return True
        return self.output.timestamp == float("-inf") or self.ready()

    def poll(self):
        if self.error:
            raise BehaviorFailure("detector_failed", str(self.error))

    def close(self):
        if self.thread is None:
            return
        self.stop.set()
        if self.thread.ident is not None:
            self.thread.join(timeout=2)
            if self.thread.is_alive():
                raise BehaviorFailure("worker_shutdown_timeout")


CAMERA_FAILURES = {
    "detector_failed": "The camera worker reported an error.",
    "detector_stalled": "The latest scene exceeded the freshness limit.",
    "worker_shutdown_timeout": "The camera worker did not stop in time.",
}
CAMERA_INVARIANTS = (Condition("detector_stalled", CameraWorker.not_stalled),)
