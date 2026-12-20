"""Portable offline descriptions, using the same inventory as live discovery."""
import json
from pathlib import Path

from .wire import PROTOCOL


def inventory(robot, providers):
    routes = {}
    entries = {}
    for provider in providers:
        description = provider.describe()
        name = description["provider"]
        if description.get("version") != 1 or description["robot_id"] != robot:
            raise ValueError("Robot namespace mismatch or unsupported manifest version")
        if name in entries:
            raise ValueError(f"Duplicate robot provider {name}")
        for kind in ("operations", "streams"):
            for key in description[kind]:
                if key in routes:
                    raise ValueError(f"Duplicate route {key} on providers {routes[key]} and {name}")
                routes[key] = name
        entries[name] = provider, description
    if not entries:
        raise ValueError("Expected at least one provider")
    return entries


def write_manifest(path, robot, config, providers):
    data = {"protocol": PROTOCOL, "robot_id": robot, "config": config,
            "providers": [m for _, m in inventory(robot, providers).values()]}
    Path(path).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf8")


class OfflineProvider:
    def __init__(self, description):
        self.description = description

    def describe(self):
        return self.description

    def open(self):
        raise RuntimeError("Offline manifests cannot open sessions. Connect to a running robot service.")


def load_manifest(path, robot, config):
    data = json.loads(Path(path).read_text(encoding="utf8"))
    if data.get("protocol") != PROTOCOL:
        raise ValueError("Unsupported adapter protocol")
    if (data.get("robot_id"), data.get("config")) != (robot, config):
        raise ValueError(f"Manifest does not match {robot}/{config}")
    providers = [OfflineProvider(m) for m in data["providers"]]
    inventory(robot, providers)
    return providers
