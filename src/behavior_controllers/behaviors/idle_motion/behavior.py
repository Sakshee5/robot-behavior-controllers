from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.composition import Condition
from ...schema.resources import ResourcePolicy
from ...schema.triggers import on_event
from ..helpers.playback import playback
from ..scheduler.idle import IDLE_EVENT, MOTION


class IdleMotion(BehaviorHandler):
    def prepare(self, arguments):
        self.generation = arguments["generation"]
        self.seconds = arguments["duration_s"]

    def still_idle(self):
        period = self.ctx.free_period(MOTION)
        return period is not None and period.generation == self.generation

    def start(self):
        self.operation = self.ctx.start("idle_shift", {"duration_s": self.seconds})

    def poll(self):
        if self.ctx.finished(self.operation):
            return {}


SPEC = Behavior(
    "idle_motion", handler=IdleMotion,
    description="Shift posture briefly during an idle period. Yield motion when another behavior needs the joints.",
    triggers=(on_event("idle_motion_due", source="scheduler"),),
    arguments=IDLE_EVENT,
    resources=ResourcePolicy(yield_to_optional=True),
    preconditions=(Condition("stale_idle_period", IdleMotion.still_idle),),
    dependencies=(playback("idle_shift", input="idle-shift.v1"),),
)
