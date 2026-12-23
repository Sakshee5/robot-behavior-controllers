"""Portable offline descriptions, using the same inventory as live discovery."""
import json
from pathlib import Path

from . import schemas
from .wire import PROTOCOL, supports_protocol


def close_timeout(manifest):
    """Allow a provider to extend the close RPC for bounded shutdown work."""
    seconds = manifest.get("close_timeout_s", 20)
    if type(seconds) is not int or not 20 <= seconds <= 120:
        raise ValueError("Expected close_timeout_s to be an integer from 20 to 120")
    return seconds


def inventory(robot, adapters, *, allow_empty=False):
    """Validate provider descriptions and index their operation and stream routes."""
    manifests, providers, ports = {}, {}, {}
    for provider in adapters:
        m = provider.describe()
        json.dumps(m, allow_nan=False)
        if not isinstance(m, dict) or not {"provider", "resources", "operations", "streams"} <= m.keys():
            raise ValueError("Incomplete adapter manifest")
        if type(m.get("version")) is not int or m.get("version") != 1 or m.get("robot_id") != robot:
            raise ValueError(f"{robot}: incompatible adapter version or robot ID")
        close_timeout(m)
        name = m["provider"]
        if not isinstance(name, str) or not name or name in providers:
            raise ValueError(f"Invalid or duplicate provider {name}")
        manifests[name], providers[name] = m, provider
        resources = m["resources"]
        if (
            not isinstance(resources, list)
            or any(not isinstance(r, str) or not r or "/" in r for r in resources)
            or len(set(resources)) != len(resources)
        ):
            raise ValueError(f"{name}: invalid resources")
        for kind in ("operations", "streams"):
            if not isinstance(m[kind], dict):
                raise TypeError(f"{name}: invalid {kind}")
            for port, info in m[kind].items():
                if (
                    not isinstance(port, str)
                    or not port
                    or "/" in port
                    or not isinstance(info, dict)
                    or not isinstance(info.get("claims"), dict)
                ):
                    raise ValueError(f"{name}: invalid {kind} descriptor")
                if port in ports:
                    raise ValueError(f"Duplicate route {port} on providers {ports[port][0]} and {name}")
                keys = ("input", "output") if kind == "operations" else ("output",)
                if any(not isinstance(info.get(k), str) or not info[k] for k in keys):
                    raise ValueError(f"{port}: missing schema ID")
                if kind == "operations" and "parameters" in info and info["input"] in schemas.INPUT_IDS:
                    raise ValueError(f"{port}: shared input {info['input']} cannot redefine parameters")
                for resource, mode in info["claims"].items():
                    if resource not in resources or mode not in ("read", "write"):
                        raise ValueError(f"{port}: invalid claim {resource}")
                ports[port] = (name, kind, info)
    if not providers and not allow_empty:
        raise ValueError("Expected at least one provider")
    return manifests, providers, ports


def write_manifest(path, robot, config, providers):
    """Emit the same portable document to a file or standard output."""
    manifests, _, _ = inventory(robot, providers)
    data = {"protocol": PROTOCOL, "robot_id": robot, "config": config,
            "providers": list(manifests.values())}
    document = json.dumps(data, indent=2, allow_nan=False)
    if path is None:
        print(document)
    else:
        Path(path).write_text(document + "\n", encoding="utf8")


class OfflineProvider:
    def __init__(self, description):
        self.description = description

    def describe(self):
        return self.description

    def open(self):
        raise RuntimeError("Offline manifests cannot open sessions. Connect to a running robot service.")


def load_manifest(path, robot, config):
    data = json.loads(Path(path).read_text(encoding="utf8"))
    if not isinstance(data, dict) or not supports_protocol(data.get("protocol")):
        raise ValueError("Unsupported adapter protocol")
    if (data.get("robot_id"), data.get("config")) != (robot, config):
        raise ValueError(f"Manifest does not match {robot}/{config}")
    if not isinstance(data.get("providers"), list):
        raise TypeError("Expected a list of providers")
    providers = [OfflineProvider(m) for m in data["providers"]]
    inventory(robot, providers)
    return providers
