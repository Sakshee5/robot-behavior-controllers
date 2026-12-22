from ...schema.lifecycle import BehaviorFailure
from ..helpers.object_target import ObjectTarget, missing_target
from ..helpers.visual_aim import VisualAim


class PointAtObject(ObjectTarget):
    def prepare(self, arguments):
        self.moved = False
        self.duration = arguments.get("duration_s")
        super().prepare(arguments)
        if len(self.matches) == 1:
            self.track_id = self.matches[0].id
            self.last_seen = self.matches[0].seen

    def refresh(self):
        """A recent wrist track can reserve a point request, but cannot steer the arm."""
        super().refresh()
        if not self.matches and self.ctx.interface("look_at").get("eye_in_hand"):
            now = self.ctx.clock()
            self.matches = [
                t for t in self.scene.tracks
                if t.box.label == self.label and 0 <= now - t.seen < self.configuration["reacquire_s"]
            ]

    def start(self):
        self.until = None
        self.aim = VisualAim.for_operation(self.ctx)
        self.waiting = False
        if not self.aim:
            self.operation = self.ctx.start("look_at", self.target())
            self.moved = True

    def target_ready(self):
        # Only visible matches may update the last sighting or supply coordinates.
        super().refresh()
        now = self.ctx.clock()
        stamp = self.scene.timestamp
        deadline = self.last_seen + self.configuration["reacquire_s"]
        if len(self.matches) > 1:
            raise BehaviorFailure("ambiguous_target")
        if self.matches and self.matches[0].id != self.track_id:
            raise BehaviorFailure("target_unavailable", f"Lost the original {self.label} while aiming.")
        if not self.matches or not 0 <= now - stamp <= self.configuration["fresh_s"]:
            if not self.waiting:
                if self.operation is not None:
                    self.stop_operation()
                    self.aim.after = self.ctx.clock() + self.aim.settle_s
                self.waiting = True
                self.ctx.record("object_not_detected")
            if now >= deadline:
                if self.matches:
                    raise BehaviorFailure("stale_detections")
                raise missing_target(self.scene, self.label)
            return False
        if self.waiting:
            if stamp > deadline:
                raise BehaviorFailure("target_unavailable", f"Timed out waiting for the original {self.label}.")
            self.waiting = False
            self.ctx.record("object_reacquired")
        self.last_seen = stamp
        return self.aim.ready(self, stamp, self.configuration["fresh_s"])

    def aligned(self):
        if not self.aim:
            return self.ctx.finished(self.operation)
        if not self.target_ready():
            return False
        aligned = self.aim.align(self, self.scene.timestamp, self.target())
        self.moved = True
        return aligned

    def poll(self):
        if self.until is None and self.aligned():
            self.until = self.ctx.clock() + self.duration
        if self.until is not None and self.ctx.clock() >= self.until:
            return {}
