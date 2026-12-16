"""Publish current face targets independently of encounter notifications."""

from collections import deque
from dataclasses import dataclass

from ...schema.behavior import launch_service
from ...schema.dependencies import stream
from ..helpers.camera_worker import CAMERA_INVARIANTS, CameraWorker
from ..helpers.face_target import FACE_SCENE
from .model import Encounter, FaceClassifier


@dataclass(frozen=True)
class FaceScene:
    timestamp: float = float("-inf")
    targets: tuple = ()

    def target(self):
        x, y, aspect = self.targets[0]
        return {"x": float(x), "y": float(y), "aspect": aspect}


class DetectFace(CameraWorker):
    model = FaceClassifier

    def start(self):
        self.output = FaceScene()
        self.encounter = Encounter()
        self.alerts = deque(maxlen=32)
        super().start()

    def process(self, model, stamp, frame):
        targets, present = model.classify(frame, self.encounter.latched)
        # OpenCV can initialize lazily during the first detection. Skip expired observations.
        if self.ctx.clock() - stamp > self.encounter.max_sample_gap_s:
            return
        self.output = FaceScene(stamp, targets)
        if self.encounter.observe(stamp, bool(targets), present):
            self.alerts.append(stamp)

    def poll(self):
        super().poll()
        while self.alerts:
            stamp = self.alerts.popleft()
            if 0 <= self.ctx.clock() - stamp <= self.configuration["max_scene_age_s"]:
                self.ctx.emit("face_alert", observed_at=stamp)


SPEC = launch_service(
    "detect_face", DetectFace, ready_timeout_s=5,
    invariants=CAMERA_INVARIANTS,
    description="Update face positions for aiming and signal new encounters when a person faces the camera.",
    dependencies=(stream("camera.rgb", "bgr8.v1"),),
    provides=FACE_SCENE,
    emits={"face_alert": {"type": "object", "additionalProperties": False}},
    configuration={"interval_s": 0.2, "max_scene_age_s": 2.0},
)
