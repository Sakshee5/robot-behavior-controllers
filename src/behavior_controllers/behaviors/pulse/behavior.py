from ...schema.triggers import EXPLICIT, SCHEDULED
from ..playback import repeated

SPEC = repeated(
    "pulse", "pulse",
    adjustable=True,
    description="Pulse the light, three times by default.",
    triggers=(EXPLICIT, SCHEDULED),
    presentation={"group": "Light"},
)
