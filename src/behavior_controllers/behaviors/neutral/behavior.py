from ...schema.behavior import Activation
from ...schema.triggers import CHILD, EXPLICIT
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "neutral",
    description="Return to the relaxed resting pose and hold it. Leaves brightness and color unchanged.",
    activation=Activation(triggers=(EXPLICIT, CHILD)),
)
