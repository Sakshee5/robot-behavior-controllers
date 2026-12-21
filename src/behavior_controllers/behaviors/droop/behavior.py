from ...schema.behavior import Activation, Presentation
from ...schema.triggers import CHILD, EXPLICIT, VOLUNTEERED
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "droop",
    description="Slouch and hold the lowered posture to convey weariness or disappointment. "
    "The pose lasts until another movement changes it.",
    activation=Activation(triggers=(EXPLICIT, VOLUNTEERED, CHILD)),
    presentation=Presentation(group="Poses"),
)
