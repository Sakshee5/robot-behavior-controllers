from behavior_adapter import schemas

from ...schema.behavior import (
    Activation,
    Behavior,
    Execution,
    Interface,
    Lifecycle,
    Timeouts,
    seconds,
    settings,
)
from ...schema.composition import Call, Condition, when
from ...schema.dependencies import Dependencies, stream
from ...schema.triggers import EXPLICIT, VOLUNTEERED
from ..helpers.object_target import (
    OBJECT_ARGS,
    OBJECT_PRECONDITIONS,
    TARGET_FAILURES,
    TRACKS,
)
from ..helpers.playback import playback
from .handler import PointAtObject

SPEC = Behavior(
    name="point_at_object",
    activation=Activation(triggers=(EXPLICIT, VOLUNTEERED)),
    description="Draw attention to one object by looking toward it briefly, then return to neutral. "
    "Requires one fresh match of the chosen type. Holds the aim for duration_s (default 3) without tracking.",
    execution=Execution(handler=PointAtObject),
    interface=Interface(
        failures={
            **TARGET_FAILURES,
            "not_neutral": "The robot did not return to neutral after pointing.",
        },
        arguments={
            **OBJECT_ARGS,
            "properties": {
                **OBJECT_ARGS["properties"],
                "duration_s": {"type": "number", "minimum": 0.1, "maximum": 30, "default": 3},
            },
        },
    ),
    configuration=settings(fresh_s=seconds(0.5)),
    dependencies=Dependencies(
        streams=(stream("body.posture", schemas.POSTURE),),
        services=(TRACKS,),
        operations=(playback("look_at", input=schemas.IMAGE_POINT),),
    ),
    timeouts=Timeouts(execution_s=45),
    lifecycle=Lifecycle(
        preconditions=OBJECT_PRECONDITIONS,
        postconditions=(
            Condition(
                "not_neutral", lambda h: h.ctx.latest("body.posture")[1]["is_neutral"], on=("success",)
            ),
        ),
        cleanup=when(Condition("moved", lambda h: h.moved), Call("neutral")),
    ),
)
