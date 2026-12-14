from ..helpers.playback import repeated

SPEC = repeated(
    "acknowledge", "nod",
    adjustable=True,
    presentation={"icon": "check"},
    description=(
        "Nod to acknowledge. Set cycles to the requested number of nods. "
        "Otherwise use 3 by default, 1 or 2 for a subtle response, or 4 or 5 for emphasis."
    ),
)
