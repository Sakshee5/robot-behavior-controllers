from ...schema.behavior import Activation
from ...schema.triggers import CHILD, EXPLICIT
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "neutral",
    description="Stop moving and return to the default resting pose. A committed movement finishes first.",
    activation=Activation(triggers=(EXPLICIT, CHILD)),
)
