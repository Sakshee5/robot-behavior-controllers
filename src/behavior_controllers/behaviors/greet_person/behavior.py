from ...schema.behavior import Activation, Behavior, Execution, Lifecycle
from ...schema.dependencies import Dependencies
from ...schema.triggers import EXPLICIT, on_event
from ..helpers.face_target import FACE_PRECONDITIONS, FACES
from ..helpers.playback import playback
from .handler import GreetPerson

SPEC = Behavior(
    name="greet_person",
    description="Turn toward a person, blink a welcome and return to neutral. Requires one fresh face detection.",
    execution=Execution(handler=GreetPerson),
    activation=Activation(triggers=(EXPLICIT, on_event("face_alert", source="detect_face"))),
    configuration={"max_age_s": 1.0},
    dependencies=Dependencies(
        services=(FACES,), operations=(playback("greet_image", input="image-point.v1"),)
    ),
    lifecycle=Lifecycle(preconditions=FACE_PRECONDITIONS),
)
