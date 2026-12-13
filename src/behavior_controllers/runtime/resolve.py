"""Compile a list of behavior names against adapter manifests without opening devices."""
import json
import re
from dataclasses import asdict, dataclass, field
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

import yaml

from ..behaviors.schema.contract import Behavior
from .provider import Provider


def profile(path):
    path = Path(path)
    if len(path.parts) == 2 and path.suffix in ("", ".yaml") and not path.is_file():
        path = Path("profiles") / path.with_suffix(".yaml")
    robot = path.parent.name
    if not re.fullmatch("[a-z][a-z0-9_]*", robot) or path.suffix != ".yaml":
        raise ValueError("Expected <robot_id>/<name>.yaml")
    names = yaml.safe_load(path.read_text(encoding="utf8"))
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise ValueError("Expected a nonempty list of behavior names")
    if len(names) != len(set(names)):
        raise ValueError("Duplicate behavior")
    return robot, sorted(names)


@dataclass
class Resolved:
    spec: Behavior
    claims: dict = field(default_factory=dict)
    ports: dict = field(default_factory=dict)
    dependencies: set = field(default_factory=set)

    def describe(self):
        data = asdict(self.spec)
        data.pop("handler")
        return dict(data, claims=self.claims, ports=self.ports)


@dataclass
class Plan:
    robot: str
    providers: dict[str, Provider]
    entries: dict[str, Resolved]
    order: tuple
    manifests: dict
    state_stream: tuple[str, str] | None = None

    def describe(self):
        return {"robot_id": self.robot, "providers": self.manifests,
                "behaviors": {n: entry.describe() for n, entry in self.entries.items()},
                "launch": [n for n in self.order if self.entries[n].spec.start == "launch"]}


def inventory(robot, adapters):
    manifests, providers, ports = {}, {}, {}
    for provider in adapters:
        m = provider.describe()
        json.dumps(m, allow_nan=False)
        if not isinstance(m, dict) or not {"provider", "resources", "operations", "streams"} <= m.keys():
            raise ValueError("Incomplete adapter manifest")
        if type(m.get("version")) is not int or m.get("version") != 1 or m.get("robot_id") != robot:
            raise ValueError(f"{robot}: incompatible adapter version or robot ID")
        name = m["provider"]
        if not isinstance(name, str) or not name or name in providers:
            raise ValueError(f"Invalid or duplicate provider {name}")
        manifests[name], providers[name] = m, provider
        resources = m["resources"]
        if (not isinstance(resources, list) or any(not isinstance(r, str) or not r or "/" in r
                                                  for r in resources)
                or len(set(resources)) != len(resources)):
            raise ValueError(f"{name}: invalid resources")
        for kind in ("operations", "streams"):
            if not isinstance(m[kind], dict):
                raise ValueError(f"{name}: invalid {kind}")
            for port, info in m[kind].items():
                if (not isinstance(port, str) or not port or "/" in port or not isinstance(info, dict)
                        or not isinstance(info.get("claims"), dict)):
                    raise ValueError(f"{name}: invalid {kind} descriptor")
                if port in ports:
                    raise ValueError(f"Ambiguous provider for {port}")
                keys = ("input", "output") if kind == "operations" else ("output",)
                if any(not isinstance(info.get(k), str) or not info[k] for k in keys):
                    raise ValueError(f"{port}: missing schema ID")
                for resource, mode in info["claims"].items():
                    if resource not in resources or mode not in ("read", "write"):
                        raise ValueError(f"{port}: invalid claim {resource}")
                ports[port] = (name, kind, info)
    return manifests, providers, ports


def resolve(robot, names, catalog, adapters, checks=None):
    names = tuple(names)
    manifests, providers, ports = inventory(robot, adapters)
    state_stream = None
    for stream, (provider, kind, info) in ports.items():
        if kind == "streams" and info.get("role") == "state":
            if state_stream is not None:
                raise ValueError("Multiple robot state streams")
            if set(info["claims"].values()) != {"read"}:
                raise ValueError(f"{stream}: robot state requires shared read access")
            state_stream = (provider, stream)
    entries, errors = {}, []
    for name in sorted(names):
        if name not in catalog:
            errors.append(f"{name}: unknown behavior")
            continue
        spec = catalog[name]
        if spec.name != name or spec.start not in {"explicit", "launch"}:
            errors.append(f"{name}: invalid identity or start mode")
        if spec.start == "launch" and not 0 < spec.ready_timeout_s < float("inf"):
            errors.append(f"{name}: a launch service requires a bounded readiness timeout")
        entry = entries[name] = Resolved(spec)
        for check in spec.startup_dependency_checks:
            target = check.name
            prefix = f"{name} -> {target}"
            if check.kind in ("ready", "declared"):
                if target not in names or target not in catalog:
                    errors.append(f"{prefix}: missing from profile")
                elif check.kind == "ready":
                    peer = catalog[target]
                    if peer.start != "launch" or not peer.ready_timeout_s or peer.provides != check.output:
                        errors.append(f"{prefix}: incompatible launch producer")
                    entry.dependencies.add(target)
            elif check.kind in ("operations", "streams"):
                if target not in ports:
                    errors.append(f"{prefix}: adapter interface missing")
                    continue
                key, kind, info = ports[target]
                if (kind != check.kind or info["output"] != check.output
                        or info.get("input", "") != check.input
                        or check.access and check.access not in info["claims"].values()):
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
        order = tuple(TopologicalSorter({n: sorted(e.dependencies) for n, e in entries.items()}).static_order())
    except CycleError as exc:
        raise ValueError(f"Cyclic launch dependencies: {exc.args[1]}") from exc
    return Plan(robot, providers, entries, order, manifests, state_stream)
