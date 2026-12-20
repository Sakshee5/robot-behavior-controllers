from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "shy",
    description="Turn away, then peek back and restore the original pose. "
    "Express bashfulness or playful hesitation.",
    presentation=Presentation(group="Gestures"),
)
