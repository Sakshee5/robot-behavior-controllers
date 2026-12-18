from ...schema.behavior import Behavior, Execution, Interface, Lifecycle
from ...schema.composition import Call, Condition, when
from ...schema.dependencies import Dependencies
from ..helpers.object_target import OBJECT_ARGS, OBJECT_PRECONDITIONS, TRACKS
from ..helpers.playback import playback
from .handler import PointAtObject

SPEC = Behavior(
    name="point_at_object",
    description="Draw attention to one object by aiming the shade briefly, then return to neutral. "
    "Requires one fresh match of the chosen type. Holds the aim for duration_s (default 3) without tracking.",
    execution=Execution(handler=PointAtObject),
    interface=Interface(
        arguments={
            **OBJECT_ARGS,
            "properties": {
                **OBJECT_ARGS["properties"],
                "duration_s": {"type": "number", "minimum": 0.1, "maximum": 30, "default": 3},
            },
        }
    ),
    dependencies=Dependencies(
        services=(TRACKS,), operations=(playback("aim_light_at", input="image-point.v1"),)
    ),
    lifecycle=Lifecycle(
        preconditions=OBJECT_PRECONDITIONS,
        cleanup=when(Condition("moved", lambda h: h.moved), Call("neutral")),
    ),
)
