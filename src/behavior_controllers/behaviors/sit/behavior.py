from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "sit",
    description="Sit down and stay seated. Use stand before walking or performing a standing action.",
    presentation=Presentation(group="Poses"),
)
