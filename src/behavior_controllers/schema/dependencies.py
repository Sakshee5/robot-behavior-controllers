from dataclasses import dataclass


@dataclass(frozen=True)
class DependencyCheck:
    kind: str
    name: str
    output: str = ""
    input: str = ""
    access: str = ""


def operation(name, *, output, access, input="empty.v1"):
    return DependencyCheck("operations", name, output, input, access)


def stream(name, output):
    return DependencyCheck("streams", name, output, access="read")


def ready(name, output):
    return DependencyCheck("ready", name, output)
