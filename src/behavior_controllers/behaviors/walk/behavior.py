from ...schema.behavior import Presentation
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "walk",
    description="Walk forward or turn for a short time, then stop. Start from standing.",
    input="walk.v1",
    presentation=Presentation(group="Motion"),
)
