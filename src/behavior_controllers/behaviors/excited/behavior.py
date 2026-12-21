from ...schema.behavior import Activation, Presentation
from ...schema.triggers import EXPLICIT, VOLUNTEERED
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "excited",
    activation=Activation(triggers=(EXPLICIT, VOLUNTEERED)),
    description="Dip and spring up with alternating turns, then return to the starting pose. "
    "An energetic flourish for delight or anticipation.",
    presentation=Presentation(group="Gestures"),
)
