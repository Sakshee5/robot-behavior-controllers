from dataclasses import dataclass, field
from typing import Literal

from behavior_adapter import schemas

Requirement = Literal["required", "optional"]


@dataclass(frozen=True)
class DependencyCheck:
    kind: str
    name: str
    output: str = ""
    input: str = ""
    access: str = ""
    metadata: dict | None = field(default=None, hash=False)
    availability: Requirement = "required"
    acquisition: Requirement = "required"


def operation(name, *, output, access, input=schemas.EMPTY, metadata=None,
              availability: Requirement = "required", acquisition: Requirement = "required"):
    """Availability checks the interface at resolution. Acquisition reserves its resources at runtime."""
    return DependencyCheck("operations", name, output, input, access, metadata, availability, acquisition)


def stream(name, output, *, metadata=None):
    return DependencyCheck("streams", name, output, access="read", metadata=metadata)


def all_sessions(capability):
    """Require this session capability on every provider used by the plan."""
    return DependencyCheck("all_sessions", capability)


def ready(name, output):
    return DependencyCheck("ready", name, output)


@dataclass(frozen=True, kw_only=True)
class Dependencies:
    """Group checks by what supplies them. A service is a ready launch producer."""

    operations: tuple[DependencyCheck, ...] = ()
    streams: tuple[DependencyCheck, ...] = ()
    services: tuple[DependencyCheck, ...] = ()
    checks: tuple[DependencyCheck, ...] = ()
    # Run ID argument, when supplied -> enabled behavior that produced the result.
    results: dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.results, dict) or not all(
            isinstance(key, str) and key and isinstance(name, str) and name for key, name in self.results.items()
        ):
            raise ValueError("Expected a mapping of run ID arguments to result producers")
        groups = {"operations": "operations", "streams": "streams", "ready": "services"}
        for group in ("operations", "streams", "services", "checks"):
            for check in getattr(self, group):
                expected = groups.get(check.kind, "checks")
                if group != expected:
                    raise ValueError(f"{check.name} belongs in dependencies.{expected}")

    def __iter__(self):
        yield from self.operations
        yield from self.streams
        yield from self.services
        yield from self.checks
