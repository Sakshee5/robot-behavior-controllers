from ...schema.behavior import Behavior
from ...schema.composition import Condition
from ...schema.resources import ResourcePolicy
from ...schema.triggers import on_event
from ..helpers.playback import playback
from ..scheduler.idle import IDLE_EVENT
from .handler import IdleMotion

SPEC = Behavior(
    "idle_motion", handler=IdleMotion,
    description="Shift posture briefly during an idle period. Yield motion when another behavior needs the joints.",
    triggers=(on_event("idle_motion_due", source="scheduler"),),
    arguments=IDLE_EVENT,
    resource_policy=ResourcePolicy(yield_to_optional=True),
    preconditions=(Condition("stale_idle_period", IdleMotion.still_idle),),
    dependencies=(playback("idle_shift", input="idle-shift.v1"),),
)
