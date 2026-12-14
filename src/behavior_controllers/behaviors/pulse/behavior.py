from ..helpers.playback import repeated

SPEC = repeated(
    "pulse", "pulse",
    adjustable=True,
    description="Pulse the light, three times by default.",
    presentation={"group": "Light"},
)
