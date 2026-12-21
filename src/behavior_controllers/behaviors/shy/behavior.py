from ...schema.behavior import Activation, Presentation
from ...schema.triggers import EXPLICIT, VOLUNTEERED
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "shy",
    activation=Activation(triggers=(EXPLICIT, VOLUNTEERED)),
    description="Turn away, then peek back and restore the original pose. "
    "Express bashfulness or playful hesitation.",
    presentation=Presentation(group="Gestures"),
)
