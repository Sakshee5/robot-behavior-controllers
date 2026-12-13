"""Publish current face targets independently of encounter notifications."""

from collections import deque
from dataclasses import dataclass

from ...schema.behavior import launch_service
from ...schema.dependencies import ready, stream
from ...schema.lifecycle import BehaviorFailure
from ..camera_worker import CameraWorker
from .model import Encounter, FaceClassifier

FACE_SCENE = "face-scene.v1"
FACES = ready("detect_face", FACE_SCENE)


@dataclass(frozen=True)
class FaceScene:
    timestamp: float = float("-inf")
    targets: tuple = ()

    def target(self, now, max_age):
        if not 0 <= now - self.timestamp <= max_age:
            raise BehaviorFailure("stale_face")
        if len(self.targets) != 1:
            raise BehaviorFailure("ambiguous_face" if self.targets else "face_unavailable")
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
    description="Watch for a new frontal face encounter.",
    dependencies=(stream("camera.rgb", "bgr8.v1"),),
    provides=FACE_SCENE,
    emits={"face_alert": {"type": "object", "additionalProperties": False}},
    configuration={"interval_s": 0.2, "max_scene_age_s": 2.0},
)
