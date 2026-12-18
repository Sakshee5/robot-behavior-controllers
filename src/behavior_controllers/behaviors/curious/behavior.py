from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "curious",
    description="Glance sideways, pause, lean in and return to the starting pose. "
    "Convey interest, puzzlement or playful skepticism without aiming at a specific target.",
    presentation=Presentation(group="Gestures"),
)
