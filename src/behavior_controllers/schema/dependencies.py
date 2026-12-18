from dataclasses import dataclass, field
from typing import Literal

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


def operation(name, *, output, access, input="empty.v1", metadata=None,
              availability: Requirement = "required", acquisition: Requirement = "required"):
    """Availability checks the interface at resolution. Acquisition reserves its resources at runtime."""
    return DependencyCheck("operations", name, output, input, access, metadata, availability, acquisition)


def stream(name, output, *, metadata=None):
    return DependencyCheck("streams", name, output, access="read", metadata=metadata)


def shared_session(capability):
    """Require a single active provider advertising this session capability."""
    return DependencyCheck("shared_session", capability)


def ready(name, output):
    return DependencyCheck("ready", name, output)


@dataclass(frozen=True, kw_only=True)
class Dependencies:
    """Group checks by what supplies them. A service is a ready launch producer."""

    operations: tuple[DependencyCheck, ...] = ()
    streams: tuple[DependencyCheck, ...] = ()
    services: tuple[DependencyCheck, ...] = ()
    checks: tuple[DependencyCheck, ...] = ()

    def __post_init__(self):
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
