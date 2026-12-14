from ...schema.triggers import EXPLICIT, SCHEDULED
from ..playback import repeated

SPEC = repeated(
    "blink", "blink",
    adjustable=True,
    description="Blink the light, three times by default.",
    triggers=(EXPLICIT, SCHEDULED),
    presentation={"group": "Light"},
)
