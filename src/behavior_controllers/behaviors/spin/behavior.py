from ...schema.behavior import Activation, Presentation
from ...schema.triggers import EXPLICIT, VOLUNTEERED
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "spin",
    activation=Activation(triggers=(EXPLICIT, VOLUNTEERED)),
    description="Make a broad, playful sweep of the base from left to right. Starts and ends at neutral.",
    presentation=Presentation(group="Gestures"),
)
