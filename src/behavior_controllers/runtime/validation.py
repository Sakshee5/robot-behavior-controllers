"""Reject invalid contracts before opening provider sessions."""

import inspect
import json
import math
from dataclasses import fields, is_dataclass

from behavior_adapter.schemas.validation import check_schema, validate_payload

from ..schema.behavior import Presentation
from ..schema.composition import Call, Condition, Group, ResultRef
from ..schema.resources import ResourcePolicy
from ..schema.triggers import CHILD, LAUNCH
from .handler import BehaviorHandler


def describe(value, *, field_name=None):
    if isinstance(value, Condition):
        if field_name == "preconditions":
            return {"reason": value.reason, "check_at": list(value.checkpoints)}
        if field_name == "postconditions":
            return {"reason": value.reason, "on": list(value.outcomes)}
        return {"reason": value.reason}
    if field_name == "handler":
        return value.__name__ if value is not None else None
    if isinstance(value, Presentation):
        return {key: item for key, item in vars(value).items() if item is not None}
    if field_name in ("inputs", "routes"):
        return {k: describe(v) for k, v in value.items()}
    if is_dataclass(value):
        return {f.name: describe(getattr(value, f.name), field_name=f.name) for f in fields(value)}
    if isinstance(value, tuple):
        return [describe(x, field_name=field_name) for x in value]
    return value


def duration(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"Invalid duration {value!r}")
    return value


def check_condition(condition, *, precondition=False, postcondition=False):
    if not isinstance(condition, Condition) or not condition.reason or not callable(condition.test):
        raise ValueError("Expected a named predicate")
    if condition.check_at is not None and (
        not precondition
        or condition.check_at
        not in (("validation",), ("before_execution",), ("validation", "before_execution"))
    ):
        raise ValueError("check_at expects validation and/or before_execution on a precondition")
    if condition.on is not None and (
        not postcondition
        or not isinstance(condition.on, tuple)
        or not condition.on
        or not set(condition.on) <= {"success", "failure", "cancellation"}
        or len(set(condition.on)) != len(condition.on)
    ):
        raise ValueError("on expects distinct exit outcomes on a postcondition")


def check_result_path(ref, schema):
    """Reject impossible paths. Dynamic fields and array lengths are checked when the call runs."""
    if not isinstance(ref.path, tuple):
        raise ValueError("Expected a tuple result path")
    for part in ref.path:
        if isinstance(part, str):
            kind = "object"
        elif type(part) is int and part >= 0:
            kind = "array"
        else:
            raise ValueError(f"Invalid result path for {ref.source}")
        if schema is False:
            raise ValueError(f"Invalid result path for {ref.source}")
        if not isinstance(schema, dict):
            schema = {}
        allowed = schema.get("type", kind)
        if kind not in (allowed if isinstance(allowed, list) else [allowed]):
            raise ValueError(f"Invalid result path for {ref.source}")
        if kind == "object":
            schema = schema.get("properties", {}).get(part, schema.get("additionalProperties", {}))
        else:
            prefix = schema.get("prefixItems", [])
            schema = prefix[part] if part < len(prefix) else schema.get("items", {})
    if schema is False:
        raise ValueError(f"Invalid result path for {ref.source}")


def validate_call(step, target, scope, in_sequence):
    if step.on_failure not in ("fail", "continue") or type(step.forward_arguments) is not bool:
        raise ValueError("Expected on_failure of fail or continue and boolean forward_arguments")
    if step.save_as is not None:
        if not in_sequence or not isinstance(step.save_as, str) or not step.save_as.isidentifier():
            raise ValueError("save_as requires a named call in a sequence")
        if step.save_as in scope or step.on_failure == "continue":
            raise ValueError("save_as requires a unique name and a successful call")
    if not isinstance(step.arguments, dict) or not isinstance(step.inputs, dict):
        raise ValueError("Expected argument and input mappings")
    if step.arguments.keys() & step.inputs.keys():
        raise ValueError("Conflicting literal and result inputs")
    for key, ref in step.inputs.items():
        if not isinstance(key, str) or not isinstance(ref, ResultRef) or ref.source not in scope:
            raise ValueError(f"Unknown result reference for {key}")
        check_result_path(ref, scope[ref.source])

    schema = target.arguments
    if not step.forward_arguments and not step.inputs:
        validate_payload(schema, step.arguments, defaults=True)
        return

    # Check known keys now. spawn() validates the assembled arguments with real values.
    props = schema.get("properties", {})
    provided = step.arguments.keys() | step.inputs.keys()
    if schema.get("additionalProperties") is False and not schema.get("patternProperties"):
        unknown = provided - props.keys()
        if unknown:
            raise ValueError(f"Unknown arguments for {step.name}: {sorted(unknown)}")
    if not step.forward_arguments:
        for key in set(schema.get("required", [])) - provided:
            prop = props.get(key)
            if not isinstance(prop, dict) or "default" not in prop:
                raise ValueError(f"Missing argument {key} for {step.name}")


def child_names(step, catalog, scope=None, *, in_sequence=False):
    scope = dict(scope or {})
    if isinstance(step, Call):
        if step.name not in catalog or CHILD not in catalog[step.name].activation.triggers:
            raise ValueError(f"Unavailable child {step.name}")
        validate_call(step, catalog[step.name].interface, scope, in_sequence)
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
        yield from child_names(child, catalog, scope, in_sequence=step.kind == "sequence")
        if isinstance(child, Call) and child.save_as:
            scope[child.save_as] = catalog[child.name].interface.result


def validate_hooks(handler, hooks):
    """Check the controller's actual call shapes before any session opens."""
    for name, arity in hooks.items():
        hook = getattr(handler, name, None)
        if (not callable(hook) or inspect.iscoroutinefunction(hook)
                or inspect.isgeneratorfunction(hook) or inspect.isasyncgenfunction(hook)):
            raise ValueError(f"{handler.__name__}.{name} must be a synchronous method")
        # Class and static methods are already bound on the class.
        implicit = not isinstance(inspect.getattr_static(handler, name), (staticmethod, classmethod))
        try:
            inspect.signature(hook).bind(*([None] * (arity + implicit)))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid {handler.__name__}.{name} hook: {exc}") from exc


def validate_spec(spec, catalog):
    execution, lifecycle = spec.execution, spec.lifecycle
    communication, concurrency = spec.communication, spec.concurrency
    timeouts = spec.timeouts
    if not isinstance(spec.presentation, Presentation) or any(
        not isinstance(value, str) or not value.strip()
        for value in vars(spec.presentation).values()
        if value is not None
    ):
        raise ValueError("Invalid behavior presentation")
    if not spec.name or execution.type not in {"immediate", "finite", "ongoing"}:
        raise ValueError("Invalid name or execution type")
    if (execution.handler is None) == (execution.composition is None):
        raise ValueError("Specify exactly one handler or composition")
    if execution.type == "immediate" and execution.composition is not None:
        raise ValueError("Use a finite or ongoing execution type for compositions")
    if execution.handler is not None:
        if not isinstance(execution.handler, type) or not issubclass(execution.handler, BehaviorHandler):
            raise ValueError("Expected a BehaviorHandler")
        if inspect.isabstract(execution.handler):
            raise ValueError("Cannot instantiate an abstract behavior handler")
        validate_hooks(execution.handler, {
            "__init__": 2, "prepare": 1, "refresh": 0, "start": 0, "poll": 0, "ready": 0,
            "ready_to_close": 0, "close": 0,
        })
    if type(execution.controls_rest) is not bool or type(execution.continue_during_rest) is not bool:
        raise ValueError("Expected boolean rest policies")
    if type(lifecycle.suspendable) is not bool:
        raise ValueError("lifecycle.suspendable must be a boolean")
    root_handler = (
        execution.handler is not None and execution.type != "immediate"
        and CHILD not in spec.activation.triggers and not spec.launch
    )
    if lifecycle.suspendable and (not root_handler or execution.controls_rest):
        raise ValueError(
            "lifecycle.suspendable requires a finite or ongoing non-launch root handler "
            "that does not control rest"
        )
    if execution.continue_during_rest and not spec.launch:
        raise ValueError("Only launch services can continue during rest")
    if execution.controls_rest:
        if (spec.launch or CHILD in spec.activation.triggers or execution.type == "immediate"
                or concurrency.policy != "reject" or concurrency.max_instances != 1):
            raise ValueError("Rest control requires a single non-launch root that rejects duplicates")
        if not any(c.kind == "all_sessions" and c.name == "rest_control" for c in spec.dependencies.checks):
            raise ValueError("Rest control requires all_sessions('rest_control')")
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
        execution.type != "finite"
        or CHILD in spec.activation.triggers
        or not execution.handler
        or lifecycle.setup
        or lifecycle.cleanup
        or lifecycle.recovery
    ):
        raise ValueError("Only finite root handlers without children may yield to optional operations")
    operations = set()
    for check in spec.dependencies:
        if check.availability not in ("required", "optional") or check.acquisition not in ("required", "optional"):
            raise ValueError("Invalid availability or acquisition")
        if check.availability == "optional" and check.kind != "operations":
            raise ValueError("Only operations can have optional availability")
        if check.kind == "operations":
            if check.name in operations:
                raise ValueError(f"duplicate operation {check.name}")
            operations.add(check.name)
        if check.acquisition == "optional":
            if check.kind != "operations" or check.access != "write":
                raise ValueError("Only write operations can have optional claims")
            if not root_handler:
                raise ValueError(
                    "Optional operations require a finite or ongoing non-launch root handler"
                )
            if spec.resources.policy.yield_to_optional:
                raise ValueError("A yielding behavior cannot request optional operations")
        if check.metadata is not None:
            check_schema(check.metadata)
    if not isinstance(spec.interface.failures, dict) or any(
        not isinstance(reason, str)
        or not reason.isidentifier()
        or not isinstance(message, str)
        or not message.strip()
        for reason, message in spec.interface.failures.items()
    ):
        raise ValueError("Expected named failure reasons with descriptions")
    for schema in (spec.interface.arguments, spec.interface.result, *communication.emits.values()):
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError("Payload schemas must describe objects")
        check_schema(schema)
    if not spec.activation.triggers:
        raise ValueError("Missing trigger")
    if spec.activation.triggers == (CHILD,):
        if concurrency.policy in ("reuse", "replace"):
            raise ValueError("Child-only behaviors cannot reuse or replace roots")
        if spec.resources.policy != ResourcePolicy():
            raise ValueError(
                "Child-only behaviors use parent grants and cannot set root resource policies"
            )
    if lifecycle.recovery is not None and not lifecycle.postconditions:
        raise ValueError("Recovery requires a postcondition to verify")
    if spec.launch:
        if (
            spec.activation.triggers != (LAUNCH,)
            or execution.type != "ongoing"
            or concurrency.max_instances != 1
        ):
            raise ValueError("Launch services must be singleton ongoing workers")
        if concurrency.policy != "reject":
            raise ValueError("Launch services cannot accept duplicates or be interrupted")
        duration(timeouts.ready_s)
        validate_payload(spec.interface.arguments, {}, defaults=True)
    elif timeouts.ready_s is not None or communication.provides:
        raise ValueError("Live producers and readiness require launch")
    if not isinstance(communication.activity_notice, str) or communication.speech not in ("silent", "optional"):
        raise ValueError("Expected an activity notice and a valid speech policy")
    if type(communication.controls_runs) is not bool or (communication.controls_runs and not spec.launch):
        raise ValueError("Only launch services can declare controls_runs=True")
    if communication.listens and (not execution.handler or execution.type != "ongoing"):
        raise ValueError("Active listeners require an ongoing handler")
    for index, listener in enumerate(communication.listens):
        if listener.kind != "event" or not listener.event or listener in communication.listens[:index]:
            raise ValueError("Invalid or duplicate listener")
        if listener.source and (
            listener.source not in catalog
            or listener.event not in catalog[listener.source].communication.emits
        ):
            raise ValueError(f"Invalid event listener {listener.event}")
    for index, trigger in enumerate(spec.activation.triggers):
        if trigger in spec.activation.triggers[:index]:
            raise ValueError("Duplicate trigger")
        if trigger.kind not in {"launch", "explicit", "child", "event"}:
            raise ValueError("Unknown trigger")
        if trigger.kind == "event":
            if trigger.source and trigger.source not in catalog:
                raise ValueError(
                    f"{spec.name} -> {trigger.source}: missing from profile for {trigger.event}"
                )
            if not trigger.event or (
                trigger.source and trigger.event not in catalog[trigger.source].communication.emits
            ):
                raise ValueError(f"Invalid event trigger {trigger.event}")
        elif trigger.source or trigger.event:
            raise ValueError("Unexpected event parameters")
    for condition in lifecycle.preconditions:
        check_condition(condition, precondition=True)
    for condition in lifecycle.postconditions:
        check_condition(condition, postcondition=True)
    for condition in lifecycle.invariants:
        check_condition(condition)
    json.dumps(describe(spec), allow_nan=False)
    return {
        child
        for step in (lifecycle.setup, execution.composition, lifecycle.cleanup, lifecycle.recovery)
        if step is not None
        for child in child_names(step, catalog)
    }
