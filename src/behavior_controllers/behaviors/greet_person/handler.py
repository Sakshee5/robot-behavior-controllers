from ...schema.lifecycle import BehaviorFailure
from ..helpers.face_target import FaceTarget
from ..helpers.visual_aim import VisualAim


class GreetPerson(FaceTarget):
    def start(self):
        self.aim = VisualAim.for_operation(self.ctx, "greet_image")
        self.reacquire_until = None
        if not self.aim:
            self.operation = self.ctx.start("greet_image", self.scene.target())

    def face_ready(self):
        # Hold the current bearing through short dropouts. Only a fresh target can resume motion.
        if self.reacquire_until is not None and self.ctx.clock() >= self.reacquire_until:
            raise BehaviorFailure("face_unavailable", "No qualifying frontal face returned before the timeout")
        self.refresh()
        if not self.aim.ready(self, self.scene.timestamp, self.configuration["max_age_s"]):
            return False
        if len(self.scene.targets) > 1:
            raise BehaviorFailure("ambiguous_face")
        if not self.scene.targets:
            self.stop_operation()
            if self.reacquire_until is None:
                self.reacquire_until = self.ctx.clock() + self.configuration["reacquire_s"]
                self.ctx.record("face_below_greeting_threshold" if self.scene.present else "face_not_detected")
            return False
        if self.reacquire_until is not None:
            self.ctx.record("face_reacquired")
            self.reacquire_until = None
        return True

    def poll(self):
        if self.aim:
            if not self.face_ready():
                return
            point = self.scene.target()
            if not self.aim.align(self, self.scene.timestamp, point):
                self.ctx.record(f"aiming_at_x={point['x']:.2f}_y={point['y']:.2f}")
                return
            self.ctx.record("face_centered")
            self.aim = None
            self.operation = self.ctx.start("greet_image", point)
        if self.ctx.finished(self.operation):
            return {}
