from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "spin",
    description="Turn the base back and forth. On an arm, turn the base and roll the gripper together "
    "for three cycles.",
    presentation=Presentation(group="Gestures"),
)
