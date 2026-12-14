from ..helpers.playback import repeated

SPEC = repeated(
    "blink", "blink",
    adjustable=True,
    description="Blink the light, three times by default.",
    presentation={"group": "Light"},
)
