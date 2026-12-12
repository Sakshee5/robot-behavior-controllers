"""Timestamped scene producer. A scene with no matches is healthy."""
from threading import Event, Thread

from ..schema.contract import Behavior, Check, Failure, Handler
from .tracks import ObjectTracks


class Detect(Handler):
    def start(self):
        self.tracks = ObjectTracks()
        self.stop = Event()
        self.error = None
        self.thread = Thread(target=self._sample, daemon=True, name="object-detector")
        self.thread.start()

    def _sample(self):
        try:
            model = self.ctx.model_factory()
            while not self.stop.is_set():
                stamp, frame = self.ctx.latest("camera.rgb")
                if stamp > self.tracks.scene.timestamp:
                    h, w = frame.shape[:2]
                    self.tracks.update(stamp, w/h, model.detect(frame))
                self.stop.wait(self.rules["interval_s"])
        except Exception as exc:
            self.error = exc

    @property
    def output(self):
        return self.tracks.scene

    def ready(self):
        return 0 <= self.ctx.clock() - self.output.timestamp <= self.rules["max_scene_age_s"]

    def poll(self):
        if self.error:
            raise Failure("detector_failed", str(self.error))
        if self.output.timestamp != float("-inf") and not self.ready():
            raise Failure("detector_stalled")

    def close(self):
        self.stop.set()
        if self.thread.ident is not None:
            self.thread.join(timeout=2)
            if self.thread.is_alive():
                raise Failure("worker_shutdown_timeout")


SPEC = Behavior("detect_objects", Detect, (
    Check("streams", "camera.rgb", "bgr8.v1", access="read"),
    Check("model", "object_detector"),
), "ongoing", start="launch", provides="object-tracks.v1", ready_timeout_s=8,
    rules={"interval_s": .12, "max_scene_age_s": 2.0})
