from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "sit",
    description="Lower into a seated posture and stay seated until asked to stand.",
    presentation=Presentation(group="Poses"),
)
