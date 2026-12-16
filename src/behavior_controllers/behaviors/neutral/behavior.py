from ...schema.triggers import CHILD, EXPLICIT
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "neutral",
    triggers=(EXPLICIT, CHILD),
    description="Return to the relaxed resting pose and hold it. Leaves brightness and color unchanged.",
)
