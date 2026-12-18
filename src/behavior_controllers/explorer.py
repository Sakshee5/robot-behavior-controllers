"""Read-only lifecycle explorer for a resolved profile."""

import inspect
import json
from pathlib import Path

from .inspection import resource_matrix
from .schema.behavior import Behavior
from .schema.composition import Call

UI = Path(__file__).parent / "ui"
STEPS = ("setup", "composition", "cleanup", "recovery")


def walk(step):
    if step is not None:
        yield step
        if not isinstance(step, Call):
            for child in step.steps:
                yield from walk(child)


def features(spec):
    """Count declarations once per behavior, even for repeated calls."""
    used = {spec.execution, spec.concurrency_policy}
    used.update(t.kind for t in spec.triggers)
    for field in ("setup", "preconditions", "invariants", "cleanup", "postconditions", "recovery",
                  "listens", "delegates", "emits", "provides", "configuration"):
        if getattr(spec, field):
            used.add(field)
    if spec.resource_policy.wait:
        used.add("wait")
    if spec.resource_policy.yield_to_optional:
        used.add("yield_to_optional")
    if any(check.acquisition == "optional" for check in spec.dependencies):
        used.add("optional operations")
    if spec.max_instances > 1:
        used.add("multiple instances")
    if spec.result_schema != {"type": "object"}:
        used.add("result constraints")
    if spec.arguments != {"type": "object", "additionalProperties": False}:
        used.add("custom arguments")
    for field in STEPS:
        for step in walk(getattr(spec, field)):
            if isinstance(step, Call):
                used.add("call")
                if step.optional:
                    used.add("optional")
                if step.forward_arguments:
                    used.add("forward_arguments")
            else:
                used.add(step.kind)
    return used


DEFAULT_FEATURES = {Behavior.execution, Behavior.concurrency_policy, *(t.kind for t in Behavior.triggers)}


def source_of(symbol):
    try:
        lines, line = inspect.getsourcelines(symbol)
        return {"location": f"{symbol.__module__}:{line}", "code": "".join(lines)}
    except (OSError, TypeError):
        return None


def predicates(spec):
    yield from (*spec.preconditions, *spec.invariants, *spec.postconditions)
    for field in STEPS:
        for step in walk(getattr(spec, field)):
            if not isinstance(step, Call) and step.condition:
                yield step.condition


def catalog(plan, *, include_source=False):
    entries = {}
    for name, entry in plan.entries.items():
        spec = entry.spec
        declaration = entry.describe()
        del declaration["timeout_s"]
        steps = declaration.pop("composition")
        used = features(spec)
        for field in ("interrupts", "interruptible_by"):
            if getattr(entry.resources, field):
                used.add(field)
        if entry.resources.lends_to or entry.resources.borrows_from:
            used.add("loans")
        entries[name] = dict(
            declaration, steps=steps,
            predicates=[dict(reason=c.reason, **source) for c in predicates(spec)
                        if (source := source_of(c.test))] if include_source else [],
            features=sorted(used), callers=[], listeners={},
        )
    for name, entry in plan.entries.items():
        for field in STEPS:
            for step in walk(getattr(entry.spec, field)):
                if isinstance(step, Call):
                    callers = entries[step.name]["callers"]
                    caller = [name, "execution" if field == "composition" else field]
                    if caller not in callers:
                        callers.append(caller)
        for event in entry.spec.emits:
            entries[name]["listeners"][event] = [
                peer for peer, other in plan.entries.items()
                if peer != name and any(t.kind == "event" and t.event == event and t.source in ("", name)
                                        for t in (*other.spec.triggers, *other.spec.listens))
            ]
    return {"robot": plan.robot, "config": plan.config, "entries": entries,
            "matrix": resource_matrix(plan), "defaults": sorted(DEFAULT_FEATURES)}


def render(plan, *, include_source=False):
    """Embed data last so even literal script end tags in descriptions stay inert."""
    data = json.dumps(catalog(plan, include_source=include_source), ensure_ascii=False, allow_nan=False)
    page = (UI / "explorer.html").read_text(encoding="utf8")
    page = page.replace("/* style */", (UI / "explorer.css").read_text(encoding="utf8"))
    page = page.replace("/* script */", (UI / "explorer.js").read_text(encoding="utf8"))
    return page.replace("<!-- catalog -->", data.replace("<", r"\u003c"))
