"""Timestamped scene producer. A scene with no matches is healthy."""

from ...schema.behavior import launch_service
from ...schema.dependencies import DependencyCheck, stream
from ..helpers.camera_worker import CAMERA_INVARIANTS, CameraWorker
from .tracks import ObjectTracks


class Detect(CameraWorker):
    def start(self):
        self.tracks = ObjectTracks()
        super().start()

    def model(self):
        return self.ctx.model_factory()

    def process(self, model, stamp, frame):
        h, w = frame.shape[:2]
        boxes = model.detect(frame)
        candidates = getattr(model, "last_candidates", None)
        self.tracks.update(stamp, w / h, boxes, candidates if isinstance(candidates, tuple) else None)

    @property
    def output(self):
        return self.tracks.scene


SPEC = launch_service(
    "detect_objects",
    Detect,
    invariants=CAMERA_INVARIANTS,
    dependencies=(
        stream("camera.rgb", "bgr8.v1"),
        DependencyCheck("model", "object_detector"),
    ),
    provides="object-tracks.v1",
    ready_timeout_s=8,
    configuration={"interval_s": 0.12, "max_scene_age_s": 2.0},
)
