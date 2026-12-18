from ...schema.behavior import Behavior, Execution, Interface, Lifecycle, Timeouts, seconds, settings
from ...schema.composition import Call, Condition, when
from ...schema.dependencies import Dependencies, stream
from ..helpers.object_target import OBJECT_ARGS, OBJECT_PRECONDITIONS, TARGET_FAILURES, TRACKS
from ..helpers.playback import playback
from .handler import PointAtObject

SPEC = Behavior(
    name="point_at_object",
    description="Draw attention to one object by aiming the shade briefly, then return to neutral. "
    "Requires one fresh match of the chosen type. Holds the aim for duration_s (default 3) without tracking.",
    execution=Execution(handler=PointAtObject),
    interface=Interface(
        failures={
            **TARGET_FAILURES,
            "not_neutral": "The lamp did not return to neutral after pointing.",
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
        streams=(stream("lamp.state", "lamp-state.v1"),),
        services=(TRACKS,),
        operations=(playback("aim_light_at", input="image-point.v1"),),
    ),
    timeouts=Timeouts(execution_s=45),
    lifecycle=Lifecycle(
        preconditions=OBJECT_PRECONDITIONS,
        postconditions=(
            Condition(
                "not_neutral", lambda h: h.ctx.latest("lamp.state")[1]["is_neutral"], on=("success",)
            ),
        ),
        cleanup=when(Condition("moved", lambda h: h.moved), Call("neutral")),
    ),
)
