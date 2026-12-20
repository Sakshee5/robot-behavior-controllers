"""Read-only views of a resolved profile shared by exports and Explorer."""

import re
from pathlib import Path

import yaml

from .runtime.dependency_resolver import SCHEMA_VERSION
from .schema.triggers import CHILD


def resource_matrix(plan):
    """Show potential required conflicts between roots, independent of live ownership."""
    rows = {}
    for name, entry in sorted(plan.entries.items()):
        resources = entry.resources
        access = {key: f"required {mode}" for key, mode in resources.required.items()}
        for operation, claims in resources.deferred.items():
            for key, mode in claims.items():
                access[key] = f"deferred {mode} ({operation})"
        for operation, claims in resources.optional.items():
            for key, mode in claims.items():
                access[key] = f"optional {mode} ({operation})"
        conflicts = {}
        if entry.spec.activation.triggers != (CHILD,):
            for peer, other in sorted(plan.entries.items()):
                if name == peer or other.spec.activation.triggers == (CHILD,):
                    continue
                shared = resources.conflicts_with(other.resources)
                if shared:
                    conflicts[peer] = shared
        rows[name] = {"access": access, "required_conflicts": conflicts}
    return rows


def export_resolved(plan, root):
    """Write one inspectable YAML file per behavior and a profile-wide index."""
    config = plan.config or "default"
    for part in (plan.robot, config, *plan.entries):
        if not re.fullmatch(r"[\w-][\w.-]*", part) or Path(part).is_reserved():
            raise ValueError(f"Invalid export name {part!r}")
    # Keep the index separate even if a behavior itself is named "resources".
    index = "resources.yaml" if "resources" not in plan.entries else "_resources.yaml"
    directory = Path(root) / plan.robot / config
    directory.mkdir(parents=True, exist_ok=True)
    matrix = resource_matrix(plan)
    for name, row in matrix.items():
        data = plan.entries[name].describe()
        for field in ("policy", "lends_to", "borrows_from", "interrupts", "interruptible_by"):
            row[field] = data["resources"][field]
        _write_yaml(directory / f"{name}.yaml", data)
    _write_yaml(directory / index, {"schema_version": SCHEMA_VERSION, "robot": plan.robot, "profile": plan.config, "behaviors": matrix})
    return directory


class _ReadableYaml(yaml.SafeDumper):
    def ignore_aliases(self, data):
        # Reused schema fragments should be readable without following anchors.
        return True


def _write_yaml(path, data):
    text = yaml.dump(data, Dumper=_ReadableYaml, sort_keys=False, allow_unicode=True, width=100)
    path.write_text("# Generated from the resolved profile. Edit the source declaration or profile.\n" + text,
                    encoding="utf8")
