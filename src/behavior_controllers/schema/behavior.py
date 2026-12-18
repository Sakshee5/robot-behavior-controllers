"""Each behavior has one execution type and one implementation."""

from dataclasses import dataclass, field

from .composition import Condition, Step
from .dependencies import DependencyCheck
from .resources import ResourcePolicy
from .triggers import EXPLICIT, LAUNCH, Trigger


@dataclass(frozen=True)
class Behavior:
    name: str
    description: str = field(default="", kw_only=True)

    execution: str = "finite"
    # Choose exactly one implementation.
    handler: type | None = None
    composition: Step | None = None

    triggers: tuple[Trigger, ...] = (EXPLICIT,)
    dependencies: tuple[DependencyCheck, ...] = ()
    provides: str = ""
    arguments: dict | None = field(default_factory=lambda: {"type": "object", "additionalProperties": False})
    result_schema: dict = field(default_factory=lambda: {"type": "object"})
    delegates: tuple[str, ...] = ()
    listens: tuple[Trigger, ...] = ()
    emits: dict[str, dict] = field(default_factory=dict)
    configuration: dict = field(default_factory=dict)
    resource_policy: ResourcePolicy = field(default_factory=ResourcePolicy)
    concurrency_policy: str = "reject"
    max_instances: int = 1

    # Time limits in seconds.
    ready_timeout_s: float | None = None
    acquisition_timeout_s: float = 5
    timeout_s: float | None = None
    cleanup_timeout_s: float = 5
    recovery_timeout_s: float = 5

    # Lifecycle steps and checks.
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


def launch_service(name, handler, *, ready_timeout_s, **options):
    """Construct a singleton ongoing behavior started by the profile."""
    return Behavior(name, "ongoing", handler, triggers=(LAUNCH,), ready_timeout_s=ready_timeout_s, **options)
