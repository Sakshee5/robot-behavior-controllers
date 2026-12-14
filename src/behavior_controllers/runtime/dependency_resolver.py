"""Compile a controller profile against adapter manifests without opening devices."""

from copy import deepcopy
from dataclasses import dataclass, field, replace
from graphlib import CycleError, TopologicalSorter

from jsonschema.exceptions import SchemaError

from ..adapters.discovery import inventory, visualizations
from ..adapters.protocols import Provider
from ..scheduling.sleep import SleepWindow
from ..schema.behavior import Behavior
from ..schema.triggers import CHILD
from .validation import child_names, describe, validate_payload, validate_spec


@dataclass
class ResolvedBehavior:
    spec: Behavior
    claims: dict = field(default_factory=dict)
    optional_claims: dict[str, dict[str, str]] = field(default_factory=dict)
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
        return dict(data, claims=self.claims, optional_claims=self.optional_claims, ports=self.ports)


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

    @property
    def required_providers(self):
        return {key for entry in self.entries.values() for key in entry.ports.values()}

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
    catalog = {n: e.spec for n, e in entries.items()}
    for loan in loans:
        lender, borrower = entries.get(loan.lender), entries.get(loan.borrower)
        prefix = f"Loan {loan.lender} -> {loan.borrower}"
        if not lender or not borrower or lender is borrower or any(
            entry.spec.triggers == (CHILD,) for entry in (lender, borrower)
        ):
            raise ValueError(f"{prefix}: expected two distinct enabled roots")
        if loan.borrower in lender.lends_to:
            raise ValueError(f"{prefix}: duplicate loan")
        if lender.spec.resources.yield_to_optional or borrower.spec.resources.yield_to_optional:
            raise ValueError(f"{prefix}: a yielding behavior cannot participate in loans")
        if lender.spec.handler is None or not callable(getattr(lender.spec.handler, "lend", None)):
            raise ValueError(f"{prefix}: lender must implement lend(resources, enabled)")
        shared = {key for key, mode in lender.claims.items() if mode == borrower.claims.get(key) == "write"}
        if not shared:
            raise ValueError(f"{prefix}: no shared write claim")
        # A suspended lender may exit before its borrower. Even a conditional
        # exit child must be able to use the parent's remaining reservations.
        for phase in ("cleanup", "recovery"):
            step = getattr(lender.spec, phase)
            if step is None:
                continue
            for child in child_names(step, catalog):
                overlap = shared.intersection(entries[child].claims)
                if overlap:
                    raise ValueError(f"{prefix}: lender {phase} requires {sorted(overlap)}")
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
    session_checks = []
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
            continue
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
            elif check.kind == "shared_session":
                session_checks.append((name, target))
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
                if check.metadata is not None:
                    try:
                        validate_payload(check.metadata, info)
                    except ValueError as exc:
                        errors.append(f"{prefix}: invalid adapter metadata: {exc}")
                entry.ports[target] = key
                if check.optional:
                    if target in entry.optional_claims:
                        errors.append(f"{prefix}: duplicate optional operation")
                    entry.optional_claims[target] = dict(info["claims"])
                    continue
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
        # Each optional operation is an independent, indivisible grant. Check
        # after expanding children, including conditional cleanup and recovery.
        seen = set(entry.claims)
        for operation, claims in entry.optional_claims.items():
            overlap = seen.intersection(claims)
            if overlap:
                raise ValueError(f"{name} -> {operation}: overlapping optional claims: {sorted(overlap)}")
            seen.update(claims)
    resolve_loans(entries, loans)
    resolve_interrupts(entries, interrupts)
    plan = ExecutionPlan(robot, providers, entries, order, manifests, state_stream, views)
    for name, capability in session_checks:
        required = plan.required_providers
        if len(required) != 1:
            raise ValueError(f"{name} requires one shared provider for {capability}, found {sorted(required)}")
        provider, = required
        if manifests[provider].get(capability) is not True:
            raise ValueError(f"{name} requires {capability}: true on provider {provider}")
    return plan
