"""The profile owns the motivations and the actions they can initiate."""

from ...schema.behavior import Communication, Timeouts, launch_service, seconds, settings
from .handler import Autonomy

POSITIVE = {"type": "number", "exclusiveMinimum": 0}
FRACTION = {"type": "number", "minimum": 0, "maximum": 1}
RATES = {"type": "object", "additionalProperties": {"type": "number", "minimum": -1, "maximum": 1}}
DRIVE = {"type": "object", "additionalProperties": False, "required": ["initial", "recovery"],
         "properties": {"initial": FRACTION, "recovery": FRACTION}}
EFFECT = {"type": "object", "additionalProperties": False,
          "properties": {phase: RATES for phase in
                         ("on_start", "while_running", "on_success", "on_failure", "on_cancel")}}
ACTIVITY = {
    "type": "object", "additionalProperties": False,
    "required": ["weight", "min_energy", "duration_s"],
    "properties": {
        "weight": POSITIVE, "min_energy": FRACTION, "drives": RATES,
        "priority_at": {"type": "object", "minProperties": 1, "additionalProperties": FRACTION},
        "quiet_s": POSITIVE,
        "duration_s": {"type": "array", "minItems": 2, "maxItems": 2, "items": POSITIVE},
        "boredom_s": POSITIVE, "cooldown_s": POSITIVE,
    },
}


def mapping(schema):
    return {"type": "object", "additionalProperties": schema, "default": {}}


SPEC = launch_service(
    name="autonomy", handler=Autonomy,
    description="Choose optional activities from observations, motivations and recent activity.",
    communication=Communication(provides="autonomy.v1", controls_runs=True, emits={
        "activity_selected": {
            "type": "object", "additionalProperties": False, "required": ["activity"],
            "properties": {"activity": {"type": "string"}},
            "description": "Autonomy proposed an activity. Wait for a confirmed start before describing it.",
        },
    }),
    configuration=settings(
        activities=mapping(ACTIVITY), effects=mapping(EFFECT),
        groups=mapping({"type": "array", "items": {"type": "string"}, "uniqueItems": True}),
        drives={**mapping(DRIVE), "required": ["energy"],
                "default": {"energy": {"initial": .8, "recovery": 1 / 120}}},
        ready_state={"type": "object", "default": {}},
        stop_energy={**FRACTION, "default": .2}, human_cancel_cooldown_s=seconds(300),
        idle_interval_s=seconds(12), forget_s=seconds(1200),
    ),
    timeouts=Timeouts(ready_s=1),
)
