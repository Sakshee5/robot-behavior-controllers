from collections import deque
from dataclasses import dataclass

from ..helpers.camera_worker import CameraWorker
from ..helpers.encounter import Encounter
from .model import FaceClassifier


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
        targets, present = model.classify(frame)
        # OpenCV can initialize lazily during the first detection. Skip expired observations.
        if self.ctx.clock() - stamp > self.encounter.max_sample_gap_s:
            return
        self.output = FaceScene(stamp, targets)
        # A wake needs fresh scenes before it can accept a greeting. Keep
        # observing without latching the encounter until a fresh awake frame.
        available = self.ctx.accepting_requests and self.ctx.device_mode == "awake"
        if self.encounter.observe(stamp, bool(targets), present, allow_alert=available):
            self.alerts.append(stamp)

    def poll(self):
        super().poll()
        if not self.ctx.accepting_requests or self.ctx.device_mode != "awake":
            self.alerts.clear()
            return
        while self.alerts:
            stamp = self.alerts.popleft()
            if 0 <= self.ctx.clock() - stamp <= self.configuration["max_scene_age_s"]:
                self.ctx.emit("face_alert", observed_at=stamp)
