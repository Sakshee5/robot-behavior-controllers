"""Closed-loop aiming for adapters that move their own camera."""

from math import hypot

from ...schema.lifecycle import BehaviorFailure
from .aim_playback import AimPlayback

# Leave time for buffered frames to clear after the final motor sample.
SETTLE_S = 0.15
AIM_FAILURES = {
    "aim_not_converging": "The camera could not center the target within bounded corrections.",
    "aim_unavailable": "The adapter lacks matching relative aiming support.",
}


class VisualAim:
    """Steer with fresh observations and verify the final pose on a settled image."""

    @classmethod
    def for_operation(cls, ctx, operation="look_at"):
        goal = ctx.interface(operation).get("eye_in_hand")
        if not goal:
            return None
        look = ctx.interface("look_at") if ctx.available("look_at") else {}
        aim = look.get("eye_in_hand")
        if not aim or any(aim[key] != goal[key] for key in ("x", "y")):
            raise BehaviorFailure("aim_unavailable", "A wrist camera requires matching relative look_at support")
        # A greeting can use the next face sample after two frame periods at 30 fps.
        return cls(goal, ctx.clock(), .07 if operation == "greet_image" else SETTLE_S, look)

    def __init__(self, goal, now, settle_s, look):
        self.goal = goal
        self.settle_s = settle_s
        self.retargetable = look.get("retargetable", False)
        self.poll_hz = look.get("poll_hz") if self.retargetable else None
        self.reset(now)

    def reset(self, now):
        self.after = now + SETTLE_S
        self.best = float("inf")
        self.misses = 0
        self.next_check = now

    def ready(self, handler, stamp, fresh_s):
        ctx = handler.ctx
        if handler.operation is not None:
            if ctx.finished(handler.operation):
                handler.operation = None
                self.after = ctx.clock() + self.settle_s
                return False
            if not self.retargetable:
                return False
            fresh_s = min(.25, fresh_s)
        return stamp > self.after and 0 <= ctx.clock() - stamp <= fresh_s

    def align(self, handler, stamp, point):
        self.after = stamp
        error = hypot(point["x"] - self.goal["x"], point["y"] - self.goal["y"])
        if error <= self.goal["tolerance"]:
            if handler.operation is not None:
                # Coast to the bounded endpoint before committing to a hold or greeting.
                return False
            self.best = float("inf")
            self.misses = 0
            return True
        # Count a lack of progress over motion intervals, not per camera frame.
        if handler.ctx.name == "follow_object" and error <= .10:
            # A moving object can stay just ahead of the arm while it follows correctly.
            self.misses = 0
            self.best = float("inf")
        elif stamp >= self.next_check:
            self.next_check = stamp + .28
            if error < self.best - .005:
                self.best = error
                self.misses = 0
            else:
                self.misses += 1
                if self.misses >= 3:
                    raise BehaviorFailure("aim_not_converging")
        if handler.operation is None:
            handler.operation = handler.ctx.start("look_at", point)
            if self.poll_hz is not None:
                handler.operation = AimPlayback(handler.operation, self.poll_hz)
        elif self.poll_hz is not None:
            handler.operation.retarget(point, stamp)
        else:
            handler.operation.retarget(point)
        return False
