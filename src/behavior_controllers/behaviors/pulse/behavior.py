from ...schema.behavior import Presentation
from ..helpers.playback import repeated

SPEC = repeated(
    "pulse",
    "pulse",
    description="Fade smoothly to dark, up to full and back to the starting brightness for a slower visual rhythm. "
    "Set cycles for the pulse count (default 3).",
    presentation=Presentation(group="Light"),
    adjustable=True,
)
