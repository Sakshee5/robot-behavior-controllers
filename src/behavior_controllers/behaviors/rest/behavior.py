from ...schema.behavior import (
    Activation,
    Behavior,
    Execution,
    Interface,
    Lifecycle,
    Presentation,
    Timeouts,
)
from ...schema.composition import Call, Condition, when
from ...schema.dependencies import Dependencies, all_sessions
from ...schema.triggers import EXPLICIT, on_event
from .handler import Rest

SPEC = Behavior(
    name="rest",
    description="Take a requested nap with mode nap and duration_s in seconds. Camera and voice stop during rest. "
    "Waking starts a fresh conversation. The scheduler controls overnight sleep.",
    execution=Execution(handler=Rest, controls_rest=True),
    activation=Activation(triggers=(EXPLICIT, on_event("sleep_due", source="scheduler"))),
    interface=Interface(
        result={
            "type": "object",
            "required": ["reason"],
            "properties": {"reason": {"enum": ["nap_completed", "morning"]}},
        },
        arguments={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "mode": {"type": "string", "enum": ["nap", "sleep"], "default": "nap"},
                "duration_s": {"type": "integer", "minimum": 1, "maximum": 86400, "examples": [900]},
            },
            "anyOf": [
                {"required": ["duration_s"]},
                {"properties": {"mode": {"const": "sleep"}}, "required": ["mode"]},
            ],
        },
    ),
    dependencies=Dependencies(checks=(all_sessions("rest_control"),)),
    lifecycle=Lifecycle(
        setup=Call("droop"),
        cleanup=when(Condition("waking", lambda h: not h.ctx.closing), Call("neutral")),
    ),
    timeouts=Timeouts(acquisition_s=15, cleanup_s=60),
    presentation=Presentation(title="Take a nap", group="Rest", form="nap"),
)
