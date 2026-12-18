"""Reject invalid contracts before opening provider sessions."""

import json
import math
from copy import deepcopy
from dataclasses import fields, is_dataclass

from jsonschema import Draft202012Validator

from ..schema.behavior import Presentation
from ..schema.composition import Call, Condition, Group
from ..schema.resources import ResourcePolicy
from ..schema.triggers import CHILD, LAUNCH
from .handler import BehaviorHandler


def describe(value, *, field_name=None):
    if isinstance(value, Condition):
        if field_name == "preconditions":
            return {"reason": value.reason, "after_setup": value.after_setup}
        return {"reason": value.reason}
    if field_name == "handler":
        return value.__name__ if value is not None else None
    if isinstance(value, Presentation):
        return {key: item for key, item in vars(value).items() if item is not None}
    if is_dataclass(value):
        return {f.name: describe(getattr(value, f.name), field_name=f.name) for f in fields(value)}
    if isinstance(value, tuple):
        return [describe(x, field_name=field_name) for x in value]
    return value


def validate_payload(schema, data, *, defaults=False):
    if not isinstance(data, dict):
        raise TypeError("Expected JSON object")
    json.dumps(data, allow_nan=False)
    if defaults:
        data = deepcopy(data)
        for key, prop in schema.get("properties", {}).items():
            if isinstance(prop, dict) and "default" in prop:
                data.setdefault(key, deepcopy(prop["default"]))
    error = next(Draft202012Validator(schema).iter_errors(data), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}")
    return data


def duration(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"Invalid duration {value!r}")
    return value


def check_condition(condition, *, precondition=False):
    if not isinstance(condition, Condition) or not condition.reason or not callable(condition.test):
        raise ValueError("Expected a named predicate")
    if type(condition.after_setup) is not bool or (condition.after_setup and not precondition):
        raise ValueError("after_setup must be a boolean and is only valid for preconditions")


def child_names(step, catalog):
    if isinstance(step, Call):
        if step.name not in catalog or CHILD not in catalog[step.name].activation.triggers:
            raise ValueError(f"Unavailable child {step.name}")
        if not step.forward_arguments:
            validate_payload(catalog[step.name].interface.arguments, step.arguments, defaults=True)
        yield step.name
        return
    if not isinstance(step, Group) or not step.steps:
        raise ValueError("Expected a Call or nonempty composition")
    if step.kind not in {"sequence", "parallel", "race", "fallback", "retry", "when", "loop"}:
        raise ValueError(f"Unknown composition {step.kind}")
    if step.kind in ("retry", "when", "loop") and len(step.steps) != 1:
        raise ValueError(f"{step.kind} needs one step")
    if step.kind in ("when", "loop"):
        check_condition(step.condition)
    elif step.condition is not None:
        raise ValueError(f"Unexpected condition on {step.kind}")
    if (
        type(step.limit) is not int
        or step.limit < 1
        or step.kind not in ("loop", "retry")
        and step.limit != 1
    ):
        raise ValueError("Invalid repetition limit")
    for child in step.steps:
        yield from child_names(child, catalog)


def validate_spec(spec, catalog):
    execution, lifecycle = spec.execution, spec.lifecycle
    communication, concurrency = spec.communication, spec.concurrency
    timeouts = spec.timeouts
    if not isinstance(spec.presentation, Presentation) or any(
        not isinstance(value, str) or not value.strip() for value in vars(spec.presentation).values()
        if value is not None
    ):
        raise ValueError("Invalid behavior presentation")
    if not spec.name or execution.type not in {"immediate", "finite", "ongoing"}:
        raise ValueError("Invalid name or execution type")
    if (execution.handler is None) == (execution.composition is None):
        raise ValueError("Specify exactly one handler or composition")
    if execution.type == "immediate" and execution.composition is not None:
        raise ValueError("Use a finite or ongoing execution type for compositions")
    if execution.handler and not issubclass(execution.handler, BehaviorHandler):
        raise ValueError("Expected a BehaviorHandler")
    if concurrency.policy not in ("reject", "reuse", "replace", "queue"):
        raise ValueError("Invalid concurrency policy")
    if type(concurrency.max_instances) is not int or concurrency.max_instances < 1:
        raise ValueError("Invalid instance count")
    for value in (timeouts.acquisition_s, timeouts.cleanup_s, timeouts.recovery_s):
        duration(value)
    if timeouts.execution_s is not None:
        duration(timeouts.execution_s)
    if type(spec.resources.policy.wait) is not bool:
        raise ValueError("wait must be a boolean")
    if type(spec.resources.policy.yield_to_optional) is not bool:
        raise ValueError("yield_to_optional must be a boolean")
    if spec.resources.policy.yield_to_optional and (
        execution.type != "finite" or CHILD in spec.activation.triggers or not execution.handler
        or lifecycle.setup or lifecycle.cleanup or lifecycle.recovery
    ):
        raise ValueError("Only finite root handlers without children may yield to optional operations")
    operations = set()
    for check in spec.dependencies:
        if check.availability not in ("required", "optional") or check.acquisition not in ("required", "optional"):
            raise ValueError("availability and acquisition must be required or optional")
        if check.availability == "optional" and check.kind != "operations":
            raise ValueError("Only operations can have optional availability")
        if check.kind == "operations":
            if check.name in operations:
                raise ValueError(f"duplicate operation {check.name}")
            operations.add(check.name)
        if check.acquisition == "optional":
            if check.kind != "operations" or check.access != "write":
                raise ValueError("Only write operations can have optional claims")
            if not execution.handler or CHILD in spec.activation.triggers or spec.launch or execution.type == "immediate":
                raise ValueError("Optional operations require a finite or ongoing non-launch root handler")
            if spec.resources.policy.yield_to_optional:
                raise ValueError("A yielding behavior cannot request optional operations")
        if check.metadata is not None:
            Draft202012Validator.check_schema(check.metadata)
    for schema in (spec.interface.arguments, spec.interface.result, *communication.emits.values()):
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError("Payload schemas must describe objects")
        Draft202012Validator.check_schema(schema)
    if not spec.activation.triggers:
        raise ValueError("Missing trigger")
    if spec.activation.triggers == (CHILD,):
        if concurrency.policy in ("reuse", "replace"):
            raise ValueError("Child-only behaviors cannot reuse or replace roots")
        if spec.resources.policy != ResourcePolicy():
            raise ValueError("Child-only behaviors use parent grants and cannot set root resource policies")
    if lifecycle.recovery is not None and not lifecycle.postconditions:
        raise ValueError("Recovery requires a postcondition to verify")
    if spec.launch:
        if spec.activation.triggers != (LAUNCH,) or execution.type != "ongoing" or concurrency.max_instances != 1:
            raise ValueError("Launch services must be singleton ongoing workers")
        if concurrency.policy != "reject":
            raise ValueError("Launch services cannot accept duplicates or be interrupted")
        duration(timeouts.ready_s)
        validate_payload(spec.interface.arguments, {}, defaults=True)
    elif timeouts.ready_s is not None or communication.provides:
        raise ValueError("Live producers and readiness require launch")
    if communication.delegates and (not spec.launch or len(set(communication.delegates)) != len(communication.delegates)
                           or not all(isinstance(n, str) and n for n in communication.delegates)):
        raise ValueError("Expected distinct delegated behavior names on a launch service")
    if communication.listens and (not execution.handler or execution.type != "ongoing"):
        raise ValueError("Active listeners require an ongoing handler")
    for index, listener in enumerate(communication.listens):
        if listener.kind != "event" or not listener.event or listener in communication.listens[:index]:
            raise ValueError("Invalid or duplicate listener")
        if listener.source and (listener.source not in catalog or listener.event not in catalog[listener.source].communication.emits):
            raise ValueError(f"Invalid event listener {listener.event}")
    for index, trigger in enumerate(spec.activation.triggers):
        if trigger in spec.activation.triggers[:index]:
            raise ValueError("Duplicate trigger")
        if trigger.kind not in {"launch", "explicit", "child", "event"}:
            raise ValueError("Unknown trigger")
        if trigger.kind == "event":
            if trigger.source and trigger.source not in catalog:
                raise ValueError(f"{spec.name} -> {trigger.source}: missing from profile for {trigger.event}")
            if not trigger.event or (trigger.source and trigger.event not in catalog[trigger.source].communication.emits):
                raise ValueError(f"Invalid event trigger {trigger.event}")
        elif trigger.source or trigger.event:
            raise ValueError("Unexpected event parameters")
    for condition in lifecycle.preconditions:
        check_condition(condition, precondition=True)
    for condition in (*lifecycle.invariants, *lifecycle.postconditions):
        check_condition(condition)
    json.dumps(describe(spec), allow_nan=False)
    return {
        child
        for step in (lifecycle.setup, execution.composition, lifecycle.cleanup, lifecycle.recovery)
        if step is not None
        for child in child_names(step, catalog)
    }
