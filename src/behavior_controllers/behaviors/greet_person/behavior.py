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
from ...schema.dependencies import Dependencies
from ...schema.triggers import EXPLICIT, on_event
from ..helpers.face_target import FACE_PRECONDITIONS, FACES
from ..helpers.playback import playback
from ..helpers.visual_aim import AIM_FAILURES
from .handler import GreetPerson

SPEC = Behavior(
    name="greet_person",
    description="Turn toward a person, greet them and return to neutral. Requires one fresh face detection.",
    execution=Execution(handler=GreetPerson),
    activation=Activation(triggers=(EXPLICIT, on_event("face_alert", source="detect_face"))),
    interface=Interface(
        failures={
            **AIM_FAILURES,
            "stale_face": "The face observation is too old.",
            "face_unavailable": "No qualifying frontal face is visible.",
            "ambiguous_face": "More than one face is visible.",
        }
    ),
    configuration=settings(max_age_s=seconds(1.0), reacquire_s=seconds(1.0)),
    dependencies=Dependencies(
        services=(FACES,),
        operations=(
            playback("greet_image", input=schemas.IMAGE_POINT),
            playback("look_at", input=schemas.IMAGE_POINT, availability="optional"),
        ),
    ),
    timeouts=Timeouts(execution_s=20),
    lifecycle=Lifecycle(preconditions=FACE_PRECONDITIONS),
)
