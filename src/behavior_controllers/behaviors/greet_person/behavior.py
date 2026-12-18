from ...schema.behavior import Behavior
from ...schema.triggers import EXPLICIT, on_event
from ..helpers.face_target import FACE_PRECONDITIONS, FACES
from ..helpers.playback import playback
from .handler import GreetPerson

SPEC = Behavior(
    "greet_person", handler=GreetPerson,
    description="Turn toward a person, blink a welcome and return to neutral. Requires one fresh face detection.",
    triggers=(EXPLICIT, on_event("face_alert", source="detect_face")),
    dependencies=(FACES, playback("greet_image", input="image-point.v1")),
    preconditions=FACE_PRECONDITIONS,
    configuration={"max_age_s": 1.0},
)
