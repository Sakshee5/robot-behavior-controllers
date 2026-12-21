"""Copy this package into behaviors/ and replace the example operations and goal."""

from behavior_controllers.schema.behavior import (
    Activation, Behavior, Concurrency, Execution, Interface, Lifecycle, Timeouts, settings,
)
from behavior_controllers.schema.composition import Condition
from behavior_controllers.schema.dependencies import Dependencies, operation
from behavior_controllers.schema.triggers import EXPLICIT

from .handler import Template

TURN = operation("turn", output="motion.v1", access="write")
SHINE = operation("shine", output="light.v1", access="write", availability="optional", acquisition="optional")

SPEC = Behavior(
    name="wind",
    description="Turn a motor for a number of work ticks. Zero runs until stopped.",
    activation=Activation(triggers=(EXPLICIT,)),
    execution=Execution(type="ongoing", handler=Template),
    configuration=settings(ticks={"type": "integer", "minimum": 0, "default": 0}),
    interface=Interface(
        arguments={"type": "object", "additionalProperties": False,
                   "properties": {"ticks": {"type": "integer", "minimum": 0}}},
        result={"type": "object", "required": ["ticks"],
                "properties": {"ticks": {"type": "integer", "minimum": 1}}},
    ),
    dependencies=Dependencies(operations=(TURN, SHINE)),
    concurrency=Concurrency(policy="reuse"),
    lifecycle=Lifecycle(
        preconditions=(Condition("drive_missing", lambda h: h.available, check_at=("before_execution",)),),
        invariants=(Condition("invalid_progress", lambda h: h.progress >= 0),),
        postconditions=(Condition("drive_still_open", lambda h: h.operation is None),),
    ),
    timeouts=Timeouts(acquisition_s=2, cleanup_s=2),
)
