"""Compile a controller profile against adapter manifests without opening devices."""

from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from graphlib import CycleError, TopologicalSorter

from behavior_adapter.manifest import inventory
from behavior_adapter.protocols import Provider
from behavior_adapter.schemas.validation import check_schema, validate_payload
from jsonschema.exceptions import SchemaError

from behavior_adapter import schemas

from ..adapters.discovery import visualizations
from ..scheduling.sleep import SleepWindow
from ..schema.behavior import Behavior, Configuration
from ..schema.resources import ResolvedInterrupt, ResolvedResources
from ..schema.triggers import CHILD, EXPLICIT, on_event
from .handler import Lender
from .validation import (
    child_names,
    describe,
    validate_hooks,
    validate_spec,
)

SCHEMA_VERSION = 2


def configure(spec, settings):
    config = spec.configuration
    if not isinstance(config, Configuration) or not isinstance(settings, dict):
        raise ValueError("Expected a Configuration and a mapping of settings")
    schema = config.schema
    if (
        not isinstance(schema, dict)
        or schema.get("type") != "object"
        or schema.get("additionalProperties") is not False
    ):
        raise ValueError("Expected a closed configuration schema")
    check_schema(schema)
    validate_payload(schema, config.values)
    if not settings:
        return spec
    if any(not isinstance(key, str) for key in settings):
        raise ValueError("Expected named configuration settings")
    values = deepcopy({**config.values, **settings})
    validate_payload(schema, values)
    return replace(spec, configuration=replace(config, values=values))


@dataclass(frozen=True)
class Binding:
    provider: str
    claims: dict[str, str]


@dataclass
class ResolvedBehavior:
    spec: Behavior
    resources: ResolvedResources = field(init=False)
    delegates: list[str] = field(default_factory=list)
    bindings: dict[str, Binding] = field(default_factory=dict)
    services: set[str] = field(default_factory=set)
    children: set[str] = field(default_factory=set)
    requires_state: bool = False

    def __post_init__(self):
        self.resources = ResolvedResources(self.spec.resources.policy)

    def describe(self):
        """Keep the authored groups and attach resolution to each interface."""
        data = {"schema_version": SCHEMA_VERSION, **describe(self.spec)}
        data["resources"] = asdict(self.resources)
        if self.requires_state:
            data["requires_state"] = True
        data["communication"]["delegates"] = list(self.delegates)
        try:
            validate_payload(self.spec.interface.arguments, {}, defaults=True)
        except (TypeError, ValueError):
            data["interface"]["accepts_empty"] = False
        else:
            data["interface"]["accepts_empty"] = True
        for group in ("operations", "streams", "services", "checks"):
            dependencies = data["dependencies"][group]
            for dependency in dependencies:
                if group != "checks":
                    del dependency["kind"]
                if group != "operations":
                    del dependency["availability"], dependency["acquisition"]
                if group in ("operations", "streams"):
                    binding = self.bindings.get(dependency["name"])
                    dependency["resolved"] = {
                        "available": binding is not None,
                        "provider": binding.provider if binding else None,
                        "claims": binding.claims.copy() if binding else {},
                    }
        return data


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
    sleep: SleepWindow = field(default_factory=SleepWindow)

    @property
    def rest_controller(self):
        return next((entry.spec for entry in self.entries.values() if entry.spec.execution.controls_rest), None)

    def supports_scheduled_rest(self):
        controller = self.rest_controller
        if controller is None:
            return False
        for entry in self.entries.values():
            if not entry.spec.execution.continue_during_rest:
                continue
            for trigger in controller.activation.triggers:
                if (trigger.kind == "event" and trigger.source in ("", entry.spec.name)
                        and trigger.event in entry.spec.communication.emits):
                    return True
        return False

    @property
    def required_providers(self):
        return {binding.provider for entry in self.entries.values() for binding in entry.bindings.values()}

    def describe(self):
        return {
            "schema_version": SCHEMA_VERSION,
            "robot_id": self.robot,
            "config": self.config,
            "visualizations": self.visualizations,
            "providers": self.manifests,
            "behaviors": {n: entry.describe() for n, entry in self.entries.items()},
            "launch": [n for n in self.order if self.entries[n].spec.launch],
        }


def validate_exit_claims(entry, entries, catalog, released, prefix):
    """Even conditional exit steps must work while the run is suspended."""
    for phase in ("cleanup", "recovery"):
        step = getattr(entry.spec.lifecycle, phase)
        if step is None:
            continue
        for child in child_names(step, catalog):
            overlap = released.intersection(entries[child].resources.required)
            if overlap:
                raise ValueError(f"{prefix} {phase} requires {sorted(overlap)}")


def resolve_loans(entries, loans, catalog):
    """Check effective claims after child grants have been included."""
    for loan in loans:
        lender, borrower = entries.get(loan.lender), entries.get(loan.borrower)
        prefix = f"Loan {loan.lender} -> {loan.borrower}"
        if not lender or not borrower or lender is borrower or any(
            entry.spec.activation.triggers == (CHILD,) for entry in (lender, borrower)
        ):
            raise ValueError(f"{prefix}: expected two distinct enabled roots")
        if loan.borrower in lender.resources.lends_to:
            raise ValueError(f"{prefix}: duplicate loan")
        if lender.spec.resources.policy.yield_to_optional or borrower.spec.resources.policy.yield_to_optional:
            raise ValueError(f"{prefix}: a yielding behavior cannot participate in loans")
        if not issubclass(lender.spec.execution.handler or object, Lender):
            raise ValueError(f"{prefix}: lender must implement suspend(resources) and resume(resources)")
        validate_hooks(lender.spec.execution.handler, {"suspend": 1, "resume": 1})
        shared = lender.resources.required_writes() & borrower.resources.required_writes()
        if not shared:
            raise ValueError(f"{prefix}: no shared write claim")
        validate_exit_claims(lender, entries, catalog, shared, f"{prefix}: lender")
        lender.resources.lends_to[loan.borrower] = sorted(shared)
        if type(loan.background) is not bool:
            raise ValueError(f"{prefix}: expected a boolean background permission")
        if loan.background:
            lender.resources.background_borrowers.append(loan.borrower)
        borrower.resources.borrows_from[loan.lender] = sorted(shared)


def resolve_interrupts(entries, rules):
    for rule in rules:
        requester, owner = entries.get(rule.requester), entries.get(rule.owner)
        prefix = f"Interrupt {rule.requester} -> {rule.owner}"
        if (not requester or not owner or requester is owner or owner.spec.launch
                or any(e.spec.activation.triggers == (CHILD,) for e in (requester, owner))):
            raise ValueError(f"{prefix}: expected distinct roots and a non-launch owner")
        if type(rule.automatic) is not bool or rule.owner in requester.resources.interrupts:
            raise ValueError(f"{prefix}: invalid or duplicate rule")
        if rule.owner in requester.resources.borrows_from:
            raise ValueError(f"{prefix}: cannot also borrow from this owner")
        conflicts = requester.resources.conflicts_with(owner.resources)
        if not conflicts:
            raise ValueError(f"{prefix}: no conflicting claim")
        permission = ResolvedInterrupt(conflicts, rule.automatic)
        requester.resources.interrupts[rule.owner] = permission
        owner.resources.interruptible_by[rule.requester] = permission


def validate_results(spec, entries):
    """Result references are separate from live services and child calls."""
    schema = spec.interface.arguments
    for argument, producer in spec.dependencies.results.items():
        prop = schema.get("properties", {}).get(argument)
        if not isinstance(prop, dict) or prop.get("type") != "string":
            raise ValueError(f"{spec.name}: {argument} must be a declared string for a previous result")
        if producer not in entries or EXPLICIT not in entries[producer].spec.activation.triggers:
            raise ValueError(f"{spec.name} -> {producer}: result requires an enabled explicit producer")


def validate_launch_claims(entries):
    """A launch service holds its required claims throughout normal operation."""
    for owner, service in entries.items():
        if not service.spec.launch:
            continue
        for name, entry in entries.items():
            triggers = entry.spec.activation.triggers
            if owner == name or triggers == (CHILD,):
                continue
            conflicts = set(entry.resources.conflicts_with(service.resources))
            if EXPLICIT in triggers:
                conflicts.difference_update(entry.resources.borrows_from.get(owner, ()))
            if conflicts:
                raise ValueError(f"{name} -> {owner}: launch service holds {sorted(conflicts)} "
                                 "without a usable loan")


def resolve_arguments(entry, entries):
    """Expose an optional argument only if its operation or delegate is available."""
    spec = entry.spec
    schema = spec.interface.arguments
    fields = schema.get("properties", {})
    resolved = {}
    for name, prop in fields.items():
        if not isinstance(prop, dict) or not ("x-requires-operation" in prop or "x-requires-delegate" in prop):
            resolved[name] = prop
            continue
        if name in schema.get("required", ()):
            raise ValueError(f"{spec.name}: required argument {name} cannot be conditional")
        prop = prop.copy()
        if "x-requires-operation" in prop:
            operation = prop.pop("x-requires-operation")
            if operation not in {check.name for check in spec.dependencies.operations}:
                raise ValueError(f"{spec.name}: undeclared operation {operation}")
            if operation not in entry.bindings:
                continue
        if "x-requires-delegate" in prop:
            service, action = prop.pop("x-requires-delegate")
            if service not in entry.services:
                raise ValueError(f"{spec.name}: undeclared service {service}")
            if action not in entries[service].delegates:
                continue
        resolved[name] = prop
    if fields != resolved:
        arguments = {**schema, "properties": resolved}
        entry.spec = replace(spec, interface=replace(spec.interface, arguments=arguments))


def route_reactions(catalog, reactions, names, delegations):
    """Compile profile choices before graph validation. Leave shared declarations untouched."""
    catalog = dict(catalog)
    seen = set()
    for rule in reactions:
        key = (rule.source, rule.event, rule.target)
        if key in seen or not {rule.source, rule.target} <= names & catalog.keys():
            raise ValueError(f"Invalid or duplicate reaction {key}")
        seen.add(key)
        target = catalog[rule.target]
        trigger = on_event(rule.event, source=rule.source)
        triggers = target.activation.triggers
        if any(t.kind == "event" and t.event == rule.event and t.source in ("", rule.source) for t in triggers):
            raise ValueError(f"Duplicate event routing for {key}")
        if rule.policy == "direct":
            catalog[rule.target] = replace(target, activation=replace(target.activation, triggers=(*triggers, trigger)))
        elif rule.policy == "autonomy" and ("autonomy", rule.target) in delegations and "autonomy" in names & catalog.keys():
            service = catalog["autonomy"]
            comm = service.communication
            routes = {**comm.routes, rule.target: (*comm.routes.get(rule.target, ()), trigger)}
            listeners = tuple(dict.fromkeys((*comm.listens, trigger)))
            catalog["autonomy"] = replace(service, communication=replace(comm, listens=listeners, routes=routes))
        else:
            raise ValueError(f"Missing policy service or autonomy delegation for {key}")
    return catalog


def resolve(robot, names, catalog, adapters, checks=None, *, reactions=(), delegations=(), loans=(), interrupts=(), settings=None):
    names = set(names)
    catalog = route_reactions(catalog, reactions, names, delegations)
    if settings is None:
        settings = {}
    if not isinstance(settings, dict) or settings.keys() - names:
        raise ValueError("Configuration settings require enabled behaviors")
    manifests, providers, ports = inventory(robot, adapters, allow_empty=True)
    views = visualizations(manifests)
    state_stream = None
    for stream, (provider, kind, info) in ports.items():
        if "required_for_actions" in info and (
            kind != "streams" or info.get("role") != "state" or type(info["required_for_actions"]) is not bool
        ):
            raise ValueError(f"{stream}: required_for_actions must be a boolean on the state stream")
        if kind == "streams" and info.get("role") == "state":
            if state_stream is not None:
                raise ValueError("Multiple robot state streams")
            if set(info["claims"].values()) != {"read"}:
                raise ValueError(f"{stream}: robot state requires shared read access")
            state_stream = (provider, stream)
    entries, errors = {}, []
    session_checks = []
    # Only follow private children that an enabled behavior actually calls.
    available = {n: spec for n, spec in catalog.items() if n in names or spec.activation.triggers == (CHILD,)}
    # Same-name SDK wrappers may use the adapter's exact public argument schema.
    for name, spec in available.items():
        if spec.interface.arguments is None:
            port = ports.get(name)
            arguments = schemas.parameters(port[2]) if port and port[1] == "operations" else None
            if not isinstance(arguments, dict):
                raise ValueError(f"{name}: missing operation parameters")
            interface = replace(spec.interface, arguments=arguments)
            available[name] = replace(spec, interface=interface)
    pending = sorted(names, reverse=True)
    while pending:
        name = pending.pop()
        if name in entries:
            continue
        if name not in catalog:
            errors.append(f"{name}: unknown behavior")
            continue
        try:
            spec = configure(available[name], settings.get(name, {}))
        except (TypeError, ValueError, SchemaError) as exc:
            errors.append(f"{name}: invalid configuration: {exc}")
            continue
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
                    if not peer.launch or not peer.communication.provides or peer.communication.provides != check.output:
                        errors.append(f"{prefix}: incompatible launch producer")
                    entry.services.add(target)
            elif check.kind == "all_sessions":
                session_checks.append((name, target))
            elif check.kind in ("operations", "streams"):
                if target not in ports:
                    if check.availability == "required":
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
                entry.bindings[target] = Binding(key, info["claims"])
                if check.acquisition == "optional":
                    entry.resources.optional[target] = dict(info["claims"])
                    continue
                if (state_stream and key == state_stream[0] and kind == "operations"
                        and "write" in info["claims"].values()
                        and manifests[key]["streams"][state_stream[1]].get("required_for_actions")):
                    entry.requires_state = True
                for resource, mode in info["claims"].items():
                    if entry.resources.required.get(resource) != "write":
                        entry.resources.required[resource] = mode
            else:
                evaluator = (checks or {}).get(check.kind)
                if not evaluator or not evaluator(check):
                    errors.append(f"{prefix}: failed {check.kind} check")
    if errors:
        raise ValueError("\n".join(errors))
    # Resolve permissions before exposing arguments that depend on a delegate.
    for source, target in delegations:
        caller, action = entries.get(source), entries.get(target)
        prefix = f"Delegation {source} -> {target}"
        if caller is None or not caller.spec.launch or caller is action:
            raise ValueError(f"{prefix}: expected a distinct enabled launch service as source")
        if action is None or EXPLICIT not in action.spec.activation.triggers:
            raise ValueError(f"{prefix}: expected an enabled explicit target")
        if target in caller.delegates:
            raise ValueError(f"{prefix}: duplicate delegation")
        caller.delegates.append(target)
    for entry in entries.values():
        resolve_arguments(entry, entries)
        validate_results(entry.spec, entries)
    try:
        order = tuple(
            TopologicalSorter(
                {n: sorted(e.services | e.children | set(e.spec.dependencies.results.values()))
                 for n, e in entries.items()}
            ).static_order()
        )
    except CycleError as exc:
        raise ValueError(f"Cyclic behavior dependencies: {exc.args[1]}") from exc
    # Reserve the union once at the root, then delegate subsets to descendants.
    resolved_catalog = {name: entry.spec for name, entry in entries.items()}
    for name in order:
        entry = entries[name]
        for child in sorted(entry.children):
            entry.requires_state |= entries[child].requires_state
            for resource, mode in entries[child].resources.required.items():
                if entry.resources.required.get(resource) != "write":
                    entry.resources.required[resource] = mode
        if entry.spec.lifecycle.suspendable:
            validate_exit_claims(
                entry, entries, resolved_catalog, set(entry.resources.required), f"{name}: lifecycle.suspendable"
            )
        # Each optional operation is an independent, indivisible grant. Check
        # after expanding children, including conditional cleanup and recovery.
        seen = set(entry.resources.required)
        for operation, claims in entry.resources.optional.items():
            overlap = seen.intersection(claims)
            if overlap:
                raise ValueError(f"{name} -> {operation}: overlapping optional claims: {sorted(overlap)}")
            seen.update(claims)
    resolve_loans(entries, loans, resolved_catalog)
    resolve_interrupts(entries, interrupts)
    validate_launch_claims(entries)
    plan = ExecutionPlan(robot, providers, entries, order, manifests, state_stream, views)
    rest_controllers = sum(entry.spec.execution.controls_rest for entry in entries.values())
    if rest_controllers > 1:
        raise ValueError("Only one behavior can control device rest")
    for entry in entries.values():
        execution = entry.spec.execution
        if execution.handler:
            execution.handler.validate_plan(entry, plan)
        # Device rest closes and restarts a service handler. A composition can
        # leave a child operating the device while its parent is paused.
        if (rest_controllers and entry.spec.launch and not execution.continue_during_rest
                and execution.composition is not None):
            raise ValueError(f"{entry.spec.name}: a launch composition cannot pause for device rest")
        if execution.continue_during_rest and entry.resources.required:
            raise ValueError(f"{entry.spec.name}: continuing during rest requires a device-free service")
        if execution.controls_rest or execution.continue_during_rest:
            for service in entry.services:
                if not entries[service].spec.execution.continue_during_rest:
                    raise ValueError(f"{entry.spec.name}: dependency {service} pauses during rest")
    for name, capability in session_checks:
        required = plan.required_providers
        if not required:
            raise ValueError(f"{name} requires a provider for {capability}")
        for provider in sorted(required):
            if manifests[provider].get(capability) is not True:
                raise ValueError(f"{name} requires {capability}: true on provider {provider}")
    return plan
