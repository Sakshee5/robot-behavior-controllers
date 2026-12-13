"""A behavior has one execution body, implemented by a handler or a composition."""

from dataclasses import dataclass, field

from .composition import Condition, Step
from .dependencies import DependencyCheck
from .resources import ResourcePolicy
from .triggers import CHILD, EXPLICIT, LAUNCH, SCHEDULED, Trigger


@dataclass(frozen=True)
class Behavior:
    name: str
    execution: str
    handler: type | None = None
    body: Step | None = None
    description: str = ""
    version: int = 1
    triggers: tuple[Trigger, ...] = (EXPLICIT, SCHEDULED, CHILD)
    dependencies: tuple[DependencyCheck, ...] = ()
    provides: str = ""
    arguments: dict = field(default_factory=lambda: {"type": "object", "additionalProperties": False})
    result_schema: dict = field(default_factory=lambda: {"type": "object"})
    emits: dict[str, dict] = field(default_factory=dict)
    configuration: dict = field(default_factory=dict)
    resources: ResourcePolicy = field(default_factory=ResourcePolicy)
    concurrency_policy: str = "reject"
    max_instances: int = 1
    ready_timeout_s: float | None = None
    acquisition_timeout_s: float = 5
    timeout_s: float | None = None
    cleanup_timeout_s: float = 5
    recovery_timeout_s: float = 5
    setup: Step | None = None
    preconditions: tuple[Condition, ...] = ()
    invariants: tuple[Condition, ...] = ()
    cleanup: Step | None = None
    postconditions: tuple[Condition, ...] = ()
    recovery: Step | None = None
    presentation: dict[str, str] = field(default_factory=dict)

    @property
    def launch(self):
        return LAUNCH in self.triggers
