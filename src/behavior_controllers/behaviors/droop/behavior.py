from ...schema.behavior import Activation, Presentation
from ...schema.triggers import CHILD, EXPLICIT
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "droop",
    description="Lower the shade and hold a slouch to convey weariness or disappointment. "
    "The pose lasts until another movement changes it.",
    activation=Activation(triggers=(EXPLICIT, CHILD)),
    presentation=Presentation(group="Poses"),
)
