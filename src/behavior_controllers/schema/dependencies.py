from dataclasses import dataclass, field


@dataclass(frozen=True)
class DependencyCheck:
    kind: str
    name: str
    output: str = ""
    input: str = ""
    access: str = ""
    metadata: dict | None = field(default=None, hash=False)


def operation(name, *, output, access, input="empty.v1", metadata=None):
    return DependencyCheck("operations", name, output, input, access, metadata)


def stream(name, output, *, metadata=None):
    return DependencyCheck("streams", name, output, access="read", metadata=metadata)


def shared_session(capability):
    """Require a single active provider advertising this session capability."""
    return DependencyCheck("shared_session", capability)


def ready(name, output):
    return DependencyCheck("ready", name, output)
