from collections import deque
from dataclasses import dataclass

from ..helpers.camera_worker import CameraWorker
from ..helpers.encounter import Encounter
from .model import FaceClassifier


@dataclass(frozen=True)
class FaceScene:
    timestamp: float = float("-inf")
    targets: tuple = ()
    present: bool = False

    def target(self):
        x, y, aspect = self.targets[0]
        return {"x": float(x), "y": float(y), "aspect": aspect}


class DetectFace(CameraWorker):
    model = FaceClassifier

    def start(self):
        self.output = FaceScene()
        self.encounter = Encounter()
        self.samples = deque(maxlen=32)
        super().start()

    def process(self, model, stamp, frame):
        targets, present = model.classify(frame)
        # OpenCV can initialize lazily during the first detection. Skip expired observations.
        if self.ctx.clock() - stamp > self.encounter.max_sample_gap_s:
            return
        self.output = FaceScene(stamp, targets, present)
        self.samples.append((self.output, self.ctx.can_trigger_actions))

    def poll(self):
        super().poll()
        since = self.alert_since()
        while self.samples:
            scene, awake = self.samples.popleft()
            stamp = scene.timestamp
            if not 0 <= self.ctx.clock() - stamp <= self.configuration["max_scene_age_s"]:
                continue
            # Preserve wake dwell without replaying a greeting captured during wake.
            qualifies = len(scene.targets) == 1 if self.moving_camera else bool(scene.targets)
            if self.encounter.observe(stamp, qualifies, scene.present, since=since,
                                      allow_alert=awake and self.ctx.can_trigger_actions):
                self.ctx.emit("face_alert", observed_at=stamp)
