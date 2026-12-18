from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "stand",
    description="Straighten up and hold a tall, alert posture. This pose lasts until another movement changes it.",
    presentation=Presentation(group="Poses"),
)
