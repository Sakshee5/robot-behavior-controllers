from ...schema.behavior import Activation
from ...schema.triggers import CHILD, EXPLICIT, VOLUNTEERED
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "neutral",
    description="Return to the relaxed resting pose and hold it.",
    activation=Activation(triggers=(EXPLICIT, VOLUNTEERED, CHILD)),
)
