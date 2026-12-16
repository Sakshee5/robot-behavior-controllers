from ..helpers.playback import repeated

SPEC = repeated(
    "blink", "blink",
    adjustable=True,
    description=(
        "Flash the light off and on at full brightness for a crisp visual beat, then restore brightness. "
        "Set cycles for the blink count (default 3)."
    ),
    presentation={"group": "Light"},
)
