from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.lifecycle import BehaviorFailure
from ...schema.triggers import on_event
from ..playback import playback
from ..scheduler.behavior import IDLE_EVENT, MOTION


class IdleMotion(BehaviorHandler):
    def prepare(self, arguments):
        period = self.ctx.free_period(MOTION)
        if period is None or period.generation != arguments["generation"]:
            raise BehaviorFailure("stale_idle_period")
        self.seconds = arguments["duration_s"]

    def start(self):
        self.operation = self.ctx.start("idle_shift", {"duration_s": self.seconds})

    def poll(self):
        if self.ctx.finished(self.operation):
            return {}


SPEC = Behavior(
    "idle_motion", handler=IdleMotion,
    description="Make a short spontaneous movement until foreground work needs the joints.",
    triggers=(on_event("idle_motion_due", source="scheduler"),),
    arguments=IDLE_EVENT,
    dependencies=(playback("idle_shift", input="idle-shift.v1"),),
)
