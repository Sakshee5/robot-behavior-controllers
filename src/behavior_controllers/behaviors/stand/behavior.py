from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "stand",
    description="Rise or straighten up into a tall, alert posture. Wait for the pose to settle before moving again.",
    presentation=Presentation(group="Poses"),
)
