"""Load the selected adapter and validate its inventory."""

import json
import re
from importlib.metadata import entry_points
from urllib.parse import urlsplit


def connector(name=None):
    """Load only the selected deployment's adapter."""
    adapters = entry_points(group="behavior_controllers.adapters")
    installed = sorted({ep.name for ep in adapters})
    if not installed:
        raise ValueError("No robot adapter installed. Install the adapter for this deployment.")
    if name is None:
        if len(installed) > 1:
            raise ValueError("Select an adapter with --adapter: " + ", ".join(installed))
        name = installed[0]
    matches = [ep for ep in adapters if ep.name == name]
    if not matches:
        raise ValueError(f"Unknown adapter {name!r}. Installed: {', '.join(installed)}")
    if len(matches) > 1:
        raise ValueError(f"Multiple installed adapters named {name!r}")
    return matches[0].load()


def visualizations(manifests, providers):
    """Collect optional local views. An explicit empty list disables the legacy viewer."""
    views = []
    if any("visualizations" in m for m in manifests.values()):
        for manifest in manifests.values():
            declared = manifest.get("visualizations", [])
            if not isinstance(declared, list):
                raise ValueError("Expected a list of visualizations")
            views.extend(declared)
    else:
        for provider in providers.values():
            url = getattr(provider, "viewer_url", None)
            if isinstance(url, str) and url:
                views.append(dict(id="viewer", title="Viewer", type="embed", placement="primary", url=url))
                break

    ids, slots = set(), set()
    for view in views:
        if not isinstance(view, dict) or not all(
            isinstance(view.get(k), str) and view[k].strip() for k in ("id", "title", "type", "placement", "url")
        ):
            raise ValueError("Incomplete visualization descriptor")
        key = view["id"]
        if key in ids or not re.fullmatch(r"[a-zA-Z0-9_.-]+", key):
            raise ValueError(f"Invalid or duplicate visualization ID: {key}")
        ids.add(key)
        if view["type"] not in ("embed", "image") or view["placement"] not in ("primary", "secondary"):
            raise ValueError(f"{key}: invalid visualization type or placement")
        url = urlsplit(view["url"])
        if (url.scheme not in ("http", "https") or url.hostname not in ("127.0.0.1", "localhost", "::1")
                or url.username is not None or url.port == 0 or "\\" in view["url"]):
            raise ValueError(f"{key}: expected a loopback visualization URL")
        controls = view.get("controls", [])
        if not isinstance(controls, list) or any(control != "reset_view" for control in controls):
            raise ValueError(f"{key}: unsupported visualization controls")
        if view["type"] == "image" and (controls or "viewport" in view):
            raise ValueError(f"{key}: static images cannot receive viewer messages")
        for field in ("viewport", "icon", "hint"):
            if field in view and (not isinstance(view[field], str) or not view[field].strip()):
                raise ValueError(f"{key}: invalid {field}")
        if "viewport" in view:
            slot = (view["url"], view["viewport"])
            if slot in slots:
                raise ValueError(f"{key}: duplicate viewport")
            slots.add(slot)
    return views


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
                    raise ValueError(f"Ambiguous provider for {port}")
                keys = ("input", "output") if kind == "operations" else ("output",)
                if any(not isinstance(info.get(k), str) or not info[k] for k in keys):
                    raise ValueError(f"{port}: missing schema ID")
                for resource, mode in info["claims"].items():
                    if resource not in resources or mode not in ("read", "write"):
                        raise ValueError(f"{port}: invalid claim {resource}")
                ports[port] = (name, kind, info)
    return manifests, providers, ports
