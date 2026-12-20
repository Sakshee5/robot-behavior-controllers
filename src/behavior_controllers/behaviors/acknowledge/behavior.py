from ...schema.behavior import Presentation
from ..helpers.playback import repeated

SPEC = repeated(
    "acknowledge",
    "nod",
    description="Nod and return to the starting angle. A single nod can quietly signal understanding. "
    "Repeat for emphasis. Set cycles to the requested count.",
    presentation=Presentation(icon="check"),
    adjustable=True,
)
