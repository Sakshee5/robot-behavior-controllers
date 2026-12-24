from ...schema.behavior import Presentation
from ..helpers.playback import repeated

SPEC = repeated(
    "acknowledge",
    "nod",
    description="Acknowledge with a brief gesture and return to the starting pose. "
    "Repeat for emphasis. Set cycles to the requested count.",
    presentation=Presentation(icon="check"),
    adjustable=True,
)
