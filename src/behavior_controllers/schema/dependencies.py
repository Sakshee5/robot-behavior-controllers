from dataclasses import dataclass


@dataclass(frozen=True)
class DependencyCheck:
    kind: str
    name: str
    output: str = ""
    input: str = ""
    access: str = ""
