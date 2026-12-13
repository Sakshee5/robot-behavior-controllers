"""Timestamped scene producer. A scene with no matches is healthy."""

from threading import Event, Thread

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.dependencies import DependencyCheck
from ...schema.lifecycle import BehaviorFailure
from ...schema.triggers import LAUNCH
from .tracks import ObjectTracks


class Detect(BehaviorHandler):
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
                    boxes = model.detect(frame)
                    candidates = getattr(model, "last_candidates", None)
                    self.tracks.update(stamp, w / h, boxes, candidates if isinstance(candidates, tuple) else None)
                self.stop.wait(self.configuration["interval_s"])
        except Exception as exc:  # noqa: BLE001 - relay worker failures to the controller thread
            self.error = exc

    @property
    def output(self):
        return self.tracks.scene

    def ready(self):
        return 0 <= self.ctx.clock() - self.output.timestamp <= self.configuration["max_scene_age_s"]

    def poll(self):
        if self.error:
            raise BehaviorFailure("detector_failed", str(self.error))
        if self.output.timestamp != float("-inf") and not self.ready():
            raise BehaviorFailure("detector_stalled")

    def close(self):
        self.stop.set()
        if self.thread.ident is not None:
            self.thread.join(timeout=2)
            if self.thread.is_alive():
                raise BehaviorFailure("worker_shutdown_timeout")


SPEC = Behavior(
    "detect_objects",
    "ongoing",
    Detect,
    dependencies=(
        DependencyCheck("streams", "camera.rgb", "bgr8.v1", access="read"),
        DependencyCheck("model", "object_detector"),
    ),
    triggers=(LAUNCH,),
    provides="object-tracks.v1",
    ready_timeout_s=8,
    configuration={"interval_s": 0.12, "max_scene_age_s": 2.0},
)
