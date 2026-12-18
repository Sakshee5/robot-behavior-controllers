from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "spin",
    description="Make a broad, playful sweep of the base from left to right. Starts and ends at neutral.",
    presentation=Presentation(group="Gestures"),
)
