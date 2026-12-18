from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "shy",
    description="Turn away and dim, then peek back and restore the original pose and light. "
    "Express bashfulness or playful hesitation.",
    presentation=Presentation(group="Gestures"),
)
