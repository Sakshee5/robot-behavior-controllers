"""Reject invalid contracts before opening provider sessions."""

import json
import math
from copy import deepcopy
from dataclasses import fields, is_dataclass

from jsonschema import Draft202012Validator

from ..schema.composition import Call, Condition, Group
from ..schema.resources import ResourcePolicy
from ..schema.triggers import CHILD, LAUNCH
from .handler import BehaviorHandler


def describe(value, *, field_name=None):
    if isinstance(value, Condition):
        if field_name == "preconditions":
            return {"reason": value.reason, "after_setup": value.after_setup}
        return {"reason": value.reason}
    if is_dataclass(value):
        return {f.name: describe(getattr(value, f.name), field_name=f.name) for f in fields(value) if f.name != "handler"}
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
        if step.name not in catalog or CHILD not in catalog[step.name].triggers:
            raise ValueError(f"Unavailable child {step.name}")
        if not step.forward_arguments:
            validate_payload(catalog[step.name].arguments, step.arguments, defaults=True)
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
    if not isinstance(spec.presentation, dict) or any(
        key not in ("title", "group", "icon") or not isinstance(value, str) or not value.strip()
        for key, value in spec.presentation.items()
    ):
        raise ValueError("Invalid behavior presentation")
    if not spec.name or spec.execution not in {"immediate", "finite", "ongoing"}:
        raise ValueError("Invalid name or execution type")
    if (spec.handler is None) == (spec.composition is None):
        raise ValueError("Specify exactly one handler or composition")
    if spec.execution == "immediate" and spec.composition is not None:
        raise ValueError("Use a finite or ongoing execution type for compositions")
    if spec.handler and not issubclass(spec.handler, BehaviorHandler):
        raise ValueError("Expected a BehaviorHandler")
    if spec.concurrency_policy not in ("reject", "reuse", "replace", "queue"):
        raise ValueError("Invalid concurrency policy")
    if type(spec.max_instances) is not int or spec.max_instances < 1:
        raise ValueError("Invalid instance count")
    for value in (spec.acquisition_timeout_s, spec.cleanup_timeout_s, spec.recovery_timeout_s):
        duration(value)
    if spec.timeout_s is not None:
        duration(spec.timeout_s)
    if type(spec.resource_policy.wait) is not bool:
        raise ValueError("wait must be a boolean")
    if type(spec.resource_policy.yield_to_optional) is not bool:
        raise ValueError("yield_to_optional must be a boolean")
    if spec.resource_policy.yield_to_optional and (
        spec.execution != "finite" or CHILD in spec.triggers or not spec.handler
        or spec.setup or spec.cleanup or spec.recovery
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
            if not spec.handler or CHILD in spec.triggers or spec.launch or spec.execution == "immediate":
                raise ValueError("Optional operations require a finite or ongoing non-launch root handler")
            if spec.resource_policy.yield_to_optional:
                raise ValueError("A yielding behavior cannot request optional operations")
        if check.metadata is not None:
            Draft202012Validator.check_schema(check.metadata)
    for schema in (spec.arguments, spec.result_schema, *spec.emits.values()):
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError("Payload schemas must describe objects")
        Draft202012Validator.check_schema(schema)
    if not spec.triggers:
        raise ValueError("Missing trigger")
    if spec.triggers == (CHILD,):
        if spec.concurrency_policy in ("reuse", "replace"):
            raise ValueError("Child-only behaviors cannot reuse or replace roots")
        if spec.resource_policy != ResourcePolicy():
            raise ValueError("Child-only behaviors use parent grants and cannot set root resource policies")
    if spec.recovery is not None and not spec.postconditions:
        raise ValueError("Recovery requires a postcondition to verify")
    if spec.launch:
        if spec.triggers != (LAUNCH,) or spec.execution != "ongoing" or spec.max_instances != 1:
            raise ValueError("Launch services must be singleton ongoing workers")
        if spec.concurrency_policy != "reject":
            raise ValueError("Launch services cannot accept duplicates or be interrupted")
        duration(spec.ready_timeout_s)
        validate_payload(spec.arguments, {}, defaults=True)
    elif spec.ready_timeout_s is not None or spec.provides:
        raise ValueError("Live producers and readiness require launch")
    if spec.delegates and (not spec.launch or len(set(spec.delegates)) != len(spec.delegates)
                           or not all(isinstance(n, str) and n for n in spec.delegates)):
        raise ValueError("Expected distinct delegated behavior names on a launch service")
    if spec.listens and (not spec.handler or spec.execution != "ongoing"):
        raise ValueError("Active listeners require an ongoing handler")
    for index, listener in enumerate(spec.listens):
        if listener.kind != "event" or not listener.event or listener in spec.listens[:index]:
            raise ValueError("Invalid or duplicate listener")
        if listener.source and (listener.source not in catalog or listener.event not in catalog[listener.source].emits):
            raise ValueError(f"Invalid event listener {listener.event}")
    for index, trigger in enumerate(spec.triggers):
        if trigger in spec.triggers[:index]:
            raise ValueError("Duplicate trigger")
        if trigger.kind not in {"launch", "explicit", "child", "event"}:
            raise ValueError("Unknown trigger")
        if trigger.kind == "event":
            if trigger.source and trigger.source not in catalog:
                raise ValueError(f"{spec.name} -> {trigger.source}: missing from profile for {trigger.event}")
            if not trigger.event or (trigger.source and trigger.event not in catalog[trigger.source].emits):
                raise ValueError(f"Invalid event trigger {trigger.event}")
        elif trigger.source or trigger.event:
            raise ValueError("Unexpected event parameters")
    for condition in spec.preconditions:
        check_condition(condition, precondition=True)
    for condition in (*spec.invariants, *spec.postconditions):
        check_condition(condition)
    json.dumps(describe(spec), allow_nan=False)
    return {
        child
        for step in (spec.setup, spec.composition, spec.cleanup, spec.recovery)
        if step is not None
        for child in child_names(step, catalog)
    }
