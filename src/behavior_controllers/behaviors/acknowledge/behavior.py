from ..playback import repeated

SPEC = repeated(
    "acknowledge", "nod",
    presentation={"icon": "check"},
    description="Nod the shade three times in acknowledgment.",
)
