from ...schema.behavior import Behavior
from ...schema.composition import Call, Condition, when
from ...schema.dependencies import shared_session
from ...schema.triggers import EXPLICIT, on_event
from .handler import Rest

SPEC = Behavior(
    "rest", handler=Rest,
    description=(
        "Take a requested nap with mode nap and duration_s in seconds. Camera and voice stop during rest. "
        "Waking starts a fresh conversation. The scheduler controls overnight sleep."
    ),
    triggers=(EXPLICIT, on_event("sleep_due", source="scheduler")),
    dependencies=(shared_session("rest_control"),),
    arguments={"type": "object", "additionalProperties": False, "properties": {
        "mode": {"type": "string", "enum": ["nap", "sleep"], "default": "nap"},
        "duration_s": {"type": "integer", "minimum": 1, "maximum": 86400, "examples": [900]},
    }, "anyOf": [{"required": ["duration_s"]}, {"properties": {"mode": {"const": "sleep"}}, "required": ["mode"]}]},
    setup=Call("droop"), cleanup=when(Condition("waking", lambda h: not h.ctx.runtime.closing), Call("neutral")),
    acquisition_timeout_s=15, cleanup_timeout_s=60,
    presentation={"title": "Take a nap", "group": "Rest"},
)
