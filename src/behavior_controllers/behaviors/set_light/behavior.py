from behavior_adapter import schemas

from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "set_light",
    description="Change the steady light level (0 off to 1 full), color (#RRGGBB) or both. "
    "Omitted settings stay as they are. Changes persist after the action finishes.",
    input=schemas.LIGHT,
)
