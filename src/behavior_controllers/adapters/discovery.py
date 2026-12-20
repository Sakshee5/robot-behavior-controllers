"""Validate local viewer URLs."""

import re
from urllib.parse import urlsplit


def visualizations(manifests):
    """Collect and validate the local views declared by providers."""
    views = []
    for manifest in manifests.values():
        declared = manifest.get("visualizations", [])
        if not isinstance(declared, list):
            raise ValueError("Expected a list of visualizations")
        views.extend(declared)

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
