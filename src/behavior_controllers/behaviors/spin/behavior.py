from ...schema.behavior import Presentation, Timeouts
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "spin",
    description="Turn the base back and forth. On an arm, turn the base and roll the gripper together "
    "for three cycles.",
    # Three full wrist sweeps require 1,080° of feedback-paced travel.
    timeouts=Timeouts(execution_s=75),
    presentation=Presentation(group="Gestures"),
)
