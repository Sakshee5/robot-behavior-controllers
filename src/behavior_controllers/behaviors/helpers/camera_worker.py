"""Sample a shared camera off the controller thread and propagate worker failures."""

from functools import cached_property
from threading import Event, Thread

from ...runtime.handler import BehaviorHandler
from ...schema.composition import Condition
from ...schema.lifecycle import BehaviorFailure
from .visual_aim import SETTLE_S


class CameraWorker(BehaviorHandler):
    thread = None

    @cached_property
    def moving_camera(self):
        return bool(self.ctx.interface("camera.rgb").get("motion_resource"))

    def start(self):
        self.stop = Event()
        self.error = None
        self.last_outage = float("-inf")
        self.thread = Thread(target=self._sample, daemon=True, name=self.ctx.name)
        self.thread.start()

    def _sample(self):
        try:
            model = self.model()
            while not self.stop.is_set():
                self._sample_frame(model)
                self.stop.wait(self.configuration["interval_s"])
        except Exception as exc:  # noqa: BLE001 - report on the controller thread
            self.error = exc

    def _sample_frame(self, model):
        try:
            stamp, frame = self.ctx.latest("camera.rgb")
        except BlockingIOError:
            # The stream is reconnecting. Only an explicit retry response renews this heartbeat.
            self.last_outage = self.ctx.clock()
            return
        if stamp > max(self.last_outage, self.output.timestamp):
            self.process(model, stamp, frame)

    def alert_since(self):
        """Motion invalidates encounter evidence, but aiming still needs the live scenes."""
        if not self.moving_camera:
            return self.last_outage
        period = self.ctx.stationary_period("camera.rgb")
        return max(self.last_outage, period.since + SETTLE_S) if period else float("inf")

    def ready(self):
        stamp = self.output.timestamp
        return (self.error is None and stamp > self.last_outage
                and 0 <= self.ctx.clock() - stamp <= self.configuration["max_scene_age_s"])

    def not_stalled(self):
        # Entry precedes start(). The readiness deadline covers the first frame,
        # and poll() reports worker exceptions with their original detail.
        # During wake, RestControl waits for fresh scenes under a readiness
        # deadline. A late frame must not turn a recoverable delay into a fault.
        if self.thread is None or self.error is not None or self.ctx.device_mode == "waking":
            return True
        stamp = max(self.output.timestamp, self.last_outage)
        return stamp == float("-inf") or 0 <= self.ctx.clock() - stamp <= self.configuration["max_scene_age_s"]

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
