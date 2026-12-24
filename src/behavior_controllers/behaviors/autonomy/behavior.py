"""Bind only profile-selected activities to the autonomy service."""

from dataclasses import replace

from behavior_adapter.schemas.validation import validate_payload

from ...schema.behavior import Communication, Timeouts, launch_service, seconds, settings
from .handler import Autonomy

POSITIVE = {"type": "number", "exclusiveMinimum": 0}
FRACTION = {"type": "number", "minimum": 0, "maximum": 1}
ACTIVITY = {
    "type": "object", "additionalProperties": False,
    "required": ["weight", "min_energy", "duration_s", "drain_s", "boredom_s", "cooldown_s"],
    "properties": {
        "weight": POSITIVE, "min_energy": FRACTION, "drain_s": POSITIVE,
        "stimulus": {"type": "string", "minLength": 1},
        "duration_s": {"type": "array", "minItems": 2, "maxItems": 2, "items": POSITIVE},
        "boredom_s": POSITIVE, "cooldown_s": POSITIVE,
    },
}

SPEC = launch_service(
    name="autonomy", handler=Autonomy,
    description="Choose optional activities from current observations, energy and recent activity.",
    communication=Communication(provides="autonomy.v1", controls_runs=True),
    configuration=settings(
        activities={"type": "object", "additionalProperties": ACTIVITY, "default": {}},
        ready_state={"type": "object", "default": {}},
        initial_energy={**FRACTION, "default": 0.8},
        stop_energy={**FRACTION, "default": 0.2},
        quiet_s=seconds(12), recovery_s=seconds(120), forget_s=seconds(1200),
    ),
    timeouts=Timeouts(ready_s=1),
)


def wire(plan):
    """Move delegates' event triggers to the listener in this deployment only."""
    service = plan.entries.get(SPEC.name)
    if not service or service.spec.execution.handler is not Autonomy:
        return
    cfg = service.spec.configuration.values
    if set(cfg["activities"]) != set(service.delegates) or not service.delegates:
        raise ValueError("Autonomy activities must match its nonempty list of delegated behaviors")
    if cfg["ready_state"] and not plan.state_stream:
        raise ValueError("Autonomy ready_state requires a state stream")
    listeners = []
    for name, activity in cfg["activities"].items():
        entry = plan.entries[name]
        spec = entry.spec
        low, high = activity["duration_s"]
        if low > high or activity["min_energy"] <= cfg["stop_energy"]:
            raise ValueError(f"Invalid autonomy duration or energy thresholds for {name}")
        if spec.execution.controls_rest:
            raise ValueError("Device rest cannot be an autonomous activity")
        validate_payload(spec.interface.arguments, {}, defaults=True)
        triggers = spec.activation.triggers
        events = [t for t in triggers if t.kind == "event"]
        if {t.event for t in events} != ({activity["stimulus"]} if "stimulus" in activity else set()):
            raise ValueError(f"Autonomy stimulus must match the event trigger for {name}")
        if events:
            listeners.extend(t for t in events if t not in listeners)
            entry.spec = replace(spec, activation=replace(
                spec.activation, triggers=tuple(t for t in triggers if t.kind != "event")))
    service.spec = replace(service.spec, communication=replace(
        service.spec.communication, listens=tuple(listeners)))
