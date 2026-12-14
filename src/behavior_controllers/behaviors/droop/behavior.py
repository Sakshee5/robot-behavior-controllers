from ...schema.triggers import CHILD, EXPLICIT
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "droop",
    triggers=(EXPLICIT, CHILD),
    description="Lower the shade into a drooping pose.",
    presentation={"group": "Poses"},
)
