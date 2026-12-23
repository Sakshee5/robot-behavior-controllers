from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "excited",
    description="Show delight or anticipation with a burst of energetic movement.",
    presentation=Presentation(group="Gestures"),
)
