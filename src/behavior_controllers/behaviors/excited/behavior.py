from ...schema.behavior import Presentation, Timeouts
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "excited",
    description="Dip and spring up with alternating turns, then return to the starting pose. "
    "An energetic flourish for delight or anticipation.",
    # Allow the arm to settle at all eleven targets, including the gripper snaps.
    timeouts=Timeouts(execution_s=45),
    presentation=Presentation(group="Gestures"),
)
