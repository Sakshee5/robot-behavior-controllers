"""Publish current face targets independently of encounter notifications."""

from collections import deque
from dataclasses import dataclass

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import launch_service
from ...schema.composition import Condition
from ...schema.dependencies import ready, stream
from ..camera_worker import CAMERA_INVARIANTS, CameraWorker
from .model import Encounter, FaceClassifier

FACE_SCENE = "face-scene.v1"
FACES = ready("detect_face", FACE_SCENE)


@dataclass(frozen=True)
class FaceScene:
    timestamp: float = float("-inf")
    targets: tuple = ()

    def target(self):
        x, y, aspect = self.targets[0]
        return {"x": float(x), "y": float(y), "aspect": aspect}


class FaceTarget(BehaviorHandler):
    def prepare(self, arguments):
        self.scene = self.ctx.output("detect_face")


FACE_PRECONDITIONS = (
    Condition("stale_face", lambda h: 0 <= h.ctx.clock() - h.scene.timestamp <= h.configuration["max_age_s"]),
    Condition("face_unavailable", lambda h: bool(h.scene.targets)),
    Condition("ambiguous_face", lambda h: len(h.scene.targets) == 1),
)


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
    description="Watch for a new frontal face encounter.",
    dependencies=(stream("camera.rgb", "bgr8.v1"),),
    provides=FACE_SCENE,
    emits={"face_alert": {"type": "object", "additionalProperties": False}},
    configuration={"interval_s": 0.2, "max_scene_age_s": 2.0},
)
