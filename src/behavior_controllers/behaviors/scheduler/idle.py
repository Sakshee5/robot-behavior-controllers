"""One idle opportunity per uninterrupted interval of free motion."""

from random import randint

MOTION = "lamp.motion"
IDLE_EVENT = {
    "type": "object", "additionalProperties": False, "required": ["duration_s", "generation"],
    "properties": {
        "duration_s": {"type": "integer", "minimum": 5, "maximum": 10},
        "generation": {"type": "integer", "minimum": 0},
    },
}


class IdlePolicy:
    def __init__(self):
        self.period = None

    def tick(self, ctx):
        period = ctx.free_period(MOTION)
        if period is None:
            return
        if period != self.period:
            self.period = period
            self.due = period.since + (randint(30, 60) if period.previous == "idle_motion" else 60)
        if self.due is not None and ctx.clock() >= self.due:
            self.due = None
            ctx.emit("idle_motion_due", {"duration_s": randint(5, 10), "generation": period.generation})
