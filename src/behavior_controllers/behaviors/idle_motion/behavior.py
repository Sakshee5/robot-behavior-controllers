from behavior_adapter import schemas

from ...schema.behavior import (
    Activation,
    Behavior,
    Execution,
    Interface,
    Lifecycle,
    Timeouts,
)
from ...schema.composition import Condition
from ...schema.dependencies import Dependencies
from ...schema.resources import ResourcePolicy, Resources
from ...schema.triggers import on_event
from ..helpers.playback import playback
from ..scheduler.idle import IDLE_EVENT
from .handler import IdleMotion

SPEC = Behavior(
    name="idle_motion",
    description="Shift posture briefly during an idle period. Yield motion when another behavior needs the joints.",
    execution=Execution(handler=IdleMotion),
    activation=Activation(triggers=(on_event("idle_motion_due", source="scheduler"),)),
    interface=Interface(
        arguments=IDLE_EVENT,
        failures={"stale_idle_period": "Motion was claimed since the idle request."},
    ),
    dependencies=Dependencies(operations=(playback("idle_shift", input=schemas.IDLE_SHIFT),)),
    resources=Resources(policy=ResourcePolicy(yield_to_optional=True)),
    timeouts=Timeouts(execution_s=20),
    lifecycle=Lifecycle(preconditions=(Condition("stale_idle_period", IdleMotion.still_idle),)),
)
