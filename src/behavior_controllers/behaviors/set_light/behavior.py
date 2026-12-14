from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "set_light",
    input="light.v1",
    description="Set brightness or RGB hex color, or both.",
)
