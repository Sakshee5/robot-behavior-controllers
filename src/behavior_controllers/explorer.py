"""Read-only lifecycle explorer for a resolved profile."""

import inspect
import json
from pathlib import Path

from .inspection import resource_matrix
from .runtime.dependency_resolver import SCHEMA_VERSION
from .schema.behavior import Activation, Concurrency, Execution
from .schema.composition import Call

UI = Path(__file__).parent / "ui"


def steps(spec):
    yield "setup", spec.lifecycle.setup
    yield "execution", spec.execution.composition
    yield "cleanup", spec.lifecycle.cleanup
    yield "recovery", spec.lifecycle.recovery


def walk(step):
    if step is not None:
        yield step
        if not isinstance(step, Call):
            for child in step.steps:
                yield from walk(child)


def features(spec):
    """Count declarations once per behavior, even for repeated calls."""
    used = {spec.execution.type, spec.concurrency.policy}
    used.update(t.kind for t in spec.activation.triggers)
    for group in (spec.lifecycle, spec.communication):
        used.update(field for field, value in vars(group).items() if value)
    if spec.dependencies.results:
        used.add("prior results")
    if spec.configuration.values:
        used.add("configuration")
    if spec.resources.policy.wait:
        used.add("wait")
    if spec.resources.policy.yield_to_optional:
        used.add("yield_to_optional")
    if any(check.acquisition == "optional" for check in spec.dependencies):
        used.add("optional operations")
    if spec.concurrency.max_instances > 1:
        used.add("multiple instances")
    if spec.interface.result != {"type": "object"}:
        used.add("result constraints")
    if spec.interface.arguments != {"type": "object", "additionalProperties": False}:
        used.add("custom arguments")
    for _, root in steps(spec):
        for step in walk(root):
            if isinstance(step, Call):
                used.add("call")
                if step.on_failure == "continue":
                    used.add("continue on failure")
                if step.inputs or step.save_as:
                    used.add("result passing")
                if step.forward_arguments:
                    used.add("forward_arguments")
            else:
                used.add(step.kind)
    return used


DEFAULT_FEATURES = {Execution.type, Concurrency.policy, *(t.kind for t in Activation.triggers)}


def source_of(symbol):
    try:
        lines, line = inspect.getsourcelines(symbol)
        return {"location": f"{symbol.__module__}:{line}", "code": "".join(lines)}
    except (OSError, TypeError):
        return None


def predicates(spec):
    yield from (*spec.lifecycle.preconditions, *spec.lifecycle.invariants, *spec.lifecycle.postconditions)
    for _, root in steps(spec):
        for step in walk(root):
            if not isinstance(step, Call) and step.condition:
                yield step.condition


def catalog(plan, *, include_source=False):
    entries = {}
    for name, entry in plan.entries.items():
        spec = entry.spec
        declaration = entry.describe()
        used = features(spec)
        for field in ("interrupts", "interruptible_by"):
            if getattr(entry.resources, field):
                used.add(field)
        if entry.resources.lends_to or entry.resources.borrows_from:
            used.add("loans")
        entries[name] = dict(
            declaration,
            predicates=[
                dict(reason=c.reason, **source) for c in predicates(spec) if (source := source_of(c.test))
            ]
            if include_source
            else [],
            features=sorted(used),
            callers=[],
            listeners={},
        )
    for name, entry in plan.entries.items():
        for field, root in steps(entry.spec):
            for step in walk(root):
                if isinstance(step, Call):
                    callers = entries[step.name]["callers"]
                    caller = [name, field]
                    if caller not in callers:
                        callers.append(caller)
        for event in entry.spec.communication.emits:
            entries[name]["listeners"][event] = [
                peer
                for peer, other in plan.entries.items()
                if peer != name
                and any(
                    t.kind == "event" and t.event == event and t.source in ("", name)
                    for t in (*other.spec.activation.triggers, *other.spec.communication.listens)
                )
            ]
    return {
        "schema_version": SCHEMA_VERSION,
        "robot": plan.robot,
        "config": plan.config,
        "entries": entries,
        "matrix": resource_matrix(plan),
        "defaults": sorted(DEFAULT_FEATURES),
    }


def render(plan, *, include_source=False):
    """Embed data last so even literal script end tags in descriptions stay inert."""
    data = json.dumps(catalog(plan, include_source=include_source), ensure_ascii=False, allow_nan=False)
    page = (UI / "explorer.html").read_text(encoding="utf8")
    page = page.replace("/* style */", (UI / "explorer.css").read_text(encoding="utf8"))
    page = page.replace("/* script */", (UI / "explorer.js").read_text(encoding="utf8"))
    return page.replace("<!-- catalog -->", data.replace("<", r"\u003c"))
