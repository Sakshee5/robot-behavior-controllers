from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "excited",
    description="Tuck down and spring up with alternating head turns, then return to the starting pose. "
    "An energetic flourish for delight or anticipation.",
    presentation=Presentation(group="Gestures"),
)
