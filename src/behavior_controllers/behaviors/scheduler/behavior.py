"""One idle opportunity per uninterrupted interval of free motion."""

from random import randint

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import launch_service

MOTION = "lamp.motion"
IDLE_EVENT = {
    "type": "object", "additionalProperties": False, "required": ["duration_s", "generation"],
    "properties": {
        "duration_s": {"type": "integer", "minimum": 5, "maximum": 10},
        "generation": {"type": "integer", "minimum": 0},
    },
}


class IdleScheduler(BehaviorHandler):
    def start(self):
        self.period = None

    def poll(self):
        period = self.ctx.free_period(MOTION)
        if period is None:
            return
        if period != self.period:
            self.period = period
            self.due = period.since + (randint(30, 60) if period.previous == "idle_motion" else 60)
        if self.due is not None and self.ctx.clock() >= self.due:
            self.due = None
            self.ctx.emit("idle_motion_due", {"duration_s": randint(5, 10), "generation": period.generation})


SPEC = launch_service(
    "scheduler", IdleScheduler, ready_timeout_s=1,
    description="Request idle motion only after uninterrupted free time.",
    emits={"idle_motion_due": IDLE_EVENT},
)
