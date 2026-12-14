"""Compile a controller profile against adapter manifests without opening devices."""

import re
from copy import deepcopy
from dataclasses import dataclass, field, replace
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

import yaml
from jsonschema.exceptions import SchemaError

from ..adapters.discovery import inventory, visualizations
from ..adapters.protocols import Provider
from ..behaviors.scheduler.sleep import SleepWindow
from ..schema.behavior import Behavior
from ..schema.resources import Interrupt, Loan
from ..schema.triggers import CHILD
from .validation import describe, validate_spec


@dataclass(frozen=True)
class Profile:
    robot: str
    names: tuple[str, ...]
    loans: tuple[Loan, ...] = ()
    interrupts: tuple[Interrupt, ...] = ()
    sleep: SleepWindow = SleepWindow()


def profile(path, *, enable=(), all_options=False):
    path = Path(path)
    if len(path.parts) == 2 and path.suffix in ("", ".yaml") and not path.is_file():
        path = Path("profiles") / path.with_suffix(".yaml")
    robot = path.parent.name
    if not re.fullmatch("[a-z][a-z0-9_]*", robot) or path.suffix != ".yaml":
        raise ValueError("Expected <robot_id>/<name>.yaml")
    data = yaml.safe_load(path.read_text(encoding="utf8"))
    if isinstance(data, list):
        data = {"behaviors": data}
    if not isinstance(data, dict):
        raise ValueError("Expected a behavior profile")
    sleep = SleepWindow.parse(data.pop("sleep", {}))
    options = data.pop("options", {})
    if not isinstance(options, dict) or set(enable) - options.keys():
        raise ValueError("Unknown profile option")
    if all_options:
        enable = options.keys()
    names, loans, interrupts = [], [], []
    for group in [data, *(options[key] for key in enable)]:
        if not isinstance(group, dict) or set(group) - {"behaviors", "loans", "interrupts"}:
            raise ValueError("Expected behaviors, loans and interrupts")
        names.extend(_names(group.get("behaviors")))
        for rule in _rules(group, "loans", {"lender", "borrower"}):
            for borrower in _names(rule["borrower"], single=True):
                loans.append(Loan(rule["lender"], borrower))
        for rule in _rules(group, "interrupts", {"requester", "owner"}, {"automatic"}):
            for requester in _names(rule["requester"], single=True):
                for owner in _names(rule["owner"], single=True):
                    interrupts.append(Interrupt(requester, owner, rule.get("automatic", False)))
    if len(names) != len(set(names)):
        raise ValueError("Duplicate behavior")
    if sleep.enabled and not {"scheduler", "rest"} <= set(names):
        raise ValueError("Scheduled sleep requires scheduler and rest")
    return Profile(robot, tuple(sorted(names)), tuple(loans), tuple(interrupts), sleep)


def _rules(group, field, required, optional=frozenset()):
    rules = group.get(field, [])
    if not isinstance(rules, list):
        raise ValueError(f"Invalid {field} list")
    for rule in rules:
        if (not isinstance(rule, dict) or not required <= rule.keys() <= required | optional
                or "lender" in rule and not isinstance(rule["lender"], str)):
            raise ValueError(f"Invalid {field} rule")
        yield rule


def _names(values, *, single=False):
    if single and isinstance(values, str):
        values = [values]
    if not isinstance(values, list) or not values or not all(isinstance(n, str) and n for n in values):
        raise ValueError("Expected a nonempty list of behavior names")
    return values


@dataclass
class ResolvedBehavior:
    spec: Behavior
    claims: dict = field(default_factory=dict)
    ports: dict = field(default_factory=dict)
    dependencies: set = field(default_factory=set)
    children: set = field(default_factory=set)
    lends_to: set[str] = field(default_factory=set)
    borrows_from: set[str] = field(default_factory=set)
    interrupts: dict[str, bool] = field(default_factory=dict)
    interruptible_by: set[str] = field(default_factory=set)

    def describe(self):
        data = describe(self.spec)
        data["resources"].update(lends_to=sorted(self.lends_to), borrows_from=sorted(self.borrows_from))
        data["resources"].update(interrupts=sorted(self.interrupts), interruptible_by=sorted(self.interruptible_by),
                                 automatic_interrupts=sorted(k for k, auto in self.interrupts.items() if auto))
        return dict(data, claims=self.claims, ports=self.ports)


@dataclass
class ExecutionPlan:
    robot: str
    providers: dict[str, Provider]
    entries: dict[str, ResolvedBehavior]
    order: tuple
    manifests: dict
    state_stream: tuple[str, str] | None = None
    visualizations: list[dict] = field(default_factory=list)
    config: str | None = None
    sleep: SleepWindow = SleepWindow()

    def describe(self):
        return {
            "robot_id": self.robot,
            "config": self.config,
            "visualizations": self.visualizations,
            "providers": self.manifests,
            "behaviors": {n: entry.describe() for n, entry in self.entries.items()},
            "launch": [n for n in self.order if self.entries[n].spec.launch],
        }


def resolve_loans(entries, loans):
    """Check effective claims after child grants have been included."""
    for loan in loans:
        lender, borrower = entries.get(loan.lender), entries.get(loan.borrower)
        prefix = f"Loan {loan.lender} -> {loan.borrower}"
        if not lender or not borrower or lender is borrower or any(
            entry.spec.triggers == (CHILD,) for entry in (lender, borrower)
        ):
            raise ValueError(f"{prefix}: expected two distinct enabled roots")
        if loan.borrower in lender.lends_to:
            raise ValueError(f"{prefix}: duplicate loan")
        if lender.spec.handler is None or not callable(getattr(lender.spec.handler, "lend", None)):
            raise ValueError(f"{prefix}: lender must implement lend(resources, enabled)")
        if not any(mode == borrower.claims.get(key) == "write" for key, mode in lender.claims.items()):
            raise ValueError(f"{prefix}: no shared write claim")
        lender.lends_to.add(loan.borrower)
        borrower.borrows_from.add(loan.lender)


def resolve_interrupts(entries, rules):
    for rule in rules:
        requester, owner = entries.get(rule.requester), entries.get(rule.owner)
        prefix = f"Interrupt {rule.requester} -> {rule.owner}"
        if (not requester or not owner or requester is owner or owner.spec.launch
                or any(e.spec.triggers == (CHILD,) for e in (requester, owner))):
            raise ValueError(f"{prefix}: expected distinct roots and a non-launch owner")
        if type(rule.automatic) is not bool or rule.owner in requester.interrupts:
            raise ValueError(f"{prefix}: invalid or duplicate rule")
        if rule.owner in requester.borrows_from:
            raise ValueError(f"{prefix}: cannot also borrow from this owner")
        shared = requester.claims.keys() & owner.claims.keys()
        if not any("write" in (requester.claims[k], owner.claims[k]) for k in shared):
            raise ValueError(f"{prefix}: no conflicting claim")
        requester.interrupts[rule.owner] = rule.automatic
        owner.interruptible_by.add(rule.requester)


def resolve(robot, names, catalog, adapters, checks=None, *, loans=(), interrupts=()):
    names = set(names)
    manifests, providers, ports = inventory(robot, adapters)
    views = visualizations(manifests, providers)
    state_stream = None
    for stream, (provider, kind, info) in ports.items():
        if kind == "streams" and info.get("role") == "state":
            if state_stream is not None:
                raise ValueError("Multiple robot state streams")
            if set(info["claims"].values()) != {"read"}:
                raise ValueError(f"{stream}: robot state requires shared read access")
            state_stream = (provider, stream)
    entries, errors = {}, []
    # Only follow private children that an enabled behavior actually calls.
    available = {n: spec for n, spec in catalog.items() if n in names or spec.triggers == (CHILD,)}
    # Same-name SDK wrappers may use the adapter's exact public argument schema.
    for name, spec in available.items():
        if spec.arguments is None:
            port = ports.get(name)
            if not port or port[1] != "operations" or not isinstance(port[2].get("parameters"), dict):
                raise ValueError(f"{name}: missing operation parameters")
            available[name] = replace(spec, arguments=deepcopy(port[2]["parameters"]))
    pending = sorted(names, reverse=True)
    while pending:
        name = pending.pop()
        if name in entries:
            continue
        if name not in catalog:
            errors.append(f"{name}: unknown behavior")
            continue
        spec = available[name]
        if spec.name != name:
            errors.append(f"{name}: invalid identity")
        entry = entries[name] = ResolvedBehavior(spec)
        try:
            entry.children = validate_spec(spec, available)
            pending.extend(sorted(entry.children - names, reverse=True))
        except (TypeError, ValueError, SchemaError) as exc:
            errors.append(f"{name}: {exc}")
        for check in spec.dependencies:
            target = check.name
            prefix = f"{name} -> {target}"
            if check.kind == "ready":
                if target not in names or target not in catalog:
                    errors.append(f"{prefix}: missing from profile")
                else:
                    peer = catalog[target]
                    if not peer.launch or not peer.provides or peer.provides != check.output:
                        errors.append(f"{prefix}: incompatible launch producer")
                    entry.dependencies.add(target)
            elif check.kind in ("operations", "streams"):
                if target not in ports:
                    errors.append(f"{prefix}: adapter interface missing")
                    continue
                key, kind, info = ports[target]
                if (
                    kind != check.kind
                    or info["output"] != check.output
                    or info.get("input", "") != check.input
                    or check.access
                    and check.access not in info["claims"].values()
                ):
                    errors.append(f"{prefix}: incompatible schema or access")
                entry.ports[target] = key
                for resource, mode in info["claims"].items():
                    if entry.claims.get(resource) != "write":
                        entry.claims[resource] = mode
            else:
                evaluator = (checks or {}).get(check.kind)
                if not evaluator or not evaluator(check):
                    errors.append(f"{prefix}: failed {check.kind} check")
    if errors:
        raise ValueError("\n".join(errors))
    try:
        order = tuple(
            TopologicalSorter(
                {n: sorted(e.dependencies | e.children) for n, e in entries.items()}
            ).static_order()
        )
    except CycleError as exc:
        raise ValueError(f"Cyclic behavior dependencies: {exc.args[1]}") from exc
    # Reserve the union once at the root, then delegate subsets to descendants.
    for name in order:
        entry = entries[name]
        for child in sorted(entry.children):
            for resource, mode in entries[child].claims.items():
                if entry.claims.get(resource) != "write":
                    entry.claims[resource] = mode
    resolve_loans(entries, loans)
    resolve_interrupts(entries, interrupts)
    return ExecutionPlan(robot, providers, entries, order, manifests, state_stream, views)
