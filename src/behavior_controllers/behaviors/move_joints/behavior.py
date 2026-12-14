from ..playback import playback_behavior

SPEC = playback_behavior(
    "move_joints",
    input="joint-targets.v1",
    description="Move selected joints in degrees.",
)
