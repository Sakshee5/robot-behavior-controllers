"""The authored behavior contract. All fields are named to keep declarations order-independent."""

from copy import deepcopy
from dataclasses import dataclass, field

from .composition import Condition, Step
from .dependencies import Dependencies
from .resources import Resources
from .triggers import EXPLICIT, LAUNCH, Trigger


@dataclass(frozen=True, kw_only=True)
class Execution:
    """Choose one main implementation. Lifecycle steps can accompany either."""

    handler: type | None = None
    type: str = "finite"
    composition: Step | None = None
    # Device-wide rest is independent of temporary resource loans.
    controls_rest: bool = False
    continue_during_rest: bool = False


@dataclass(frozen=True, kw_only=True)
class Activation:
    triggers: tuple[Trigger, ...] = (EXPLICIT,)


@dataclass(frozen=True, kw_only=True)
class Interface:
    """JSON schemas for one invocation. None imports the adapter's parameter schema."""

    arguments: dict | None = field(
        default_factory=lambda: {"type": "object", "additionalProperties": False}
    )
    result: dict = field(default_factory=lambda: {"type": "object"})
    failures: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Configuration:
    """Declared constraints and the effective deployment values."""

    schema: dict = field(default_factory=lambda: {"type": "object", "additionalProperties": False})
    values: dict = field(default_factory=dict)


def settings(**properties):
    """Each setting carries its default next to its constraints."""
    if any(not isinstance(prop, dict) or "default" not in prop for prop in properties.values()):
        raise ValueError("Each setting needs a schema with a default")
    return Configuration(
        schema={
            "type": "object",
            "additionalProperties": False,
            "properties": properties,
            "required": list(properties),
        },
        values={key: deepcopy(prop["default"]) for key, prop in properties.items()},
    )


def seconds(default):
    return {"type": "number", "exclusiveMinimum": 0, "default": default}


@dataclass(frozen=True, kw_only=True)
class Communication:
    provides: str = ""
    controls_runs: bool = False
    activity_notice: str = ""
    speech: str = "silent"
    emits: dict[str, dict] = field(default_factory=dict)
    listens: tuple[Trigger, ...] = ()
    routes: dict[str, tuple[Trigger, ...]] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Concurrency:
    policy: str = "reject"
    max_instances: int = 1


@dataclass(frozen=True, kw_only=True)
class Lifecycle:
    suspendable: bool = False
    preconditions: tuple[Condition, ...] = ()
    setup: Step | None = None
    invariants: tuple[Condition, ...] = ()
    cleanup: Step | None = None
    postconditions: tuple[Condition, ...] = ()
    recovery: Step | None = None


@dataclass(frozen=True, kw_only=True)
class Timeouts:
    ready_s: float | None = None
    acquisition_s: float = 5
    execution_s: float | None = None
    cleanup_s: float = 5
    recovery_s: float = 5


@dataclass(frozen=True, kw_only=True)
class Presentation:
    title: str | None = None
    icon: str | None = None
    group: str | None = None
    form: str | None = None
    result_view: str | None = None


@dataclass(frozen=True, kw_only=True)
class Behavior:
    name: str
    description: str = ""
    execution: Execution
    activation: Activation = field(default_factory=Activation)
    interface: Interface = field(default_factory=Interface)
    configuration: Configuration = field(default_factory=Configuration)
    dependencies: Dependencies = field(default_factory=Dependencies)
    communication: Communication = field(default_factory=Communication)
    resources: Resources = field(default_factory=Resources)
    concurrency: Concurrency = field(default_factory=Concurrency)
    lifecycle: Lifecycle = field(default_factory=Lifecycle)
    timeouts: Timeouts = field(default_factory=Timeouts)
    presentation: Presentation = field(default_factory=Presentation)

    @property
    def launch(self):
        return LAUNCH in self.activation.triggers


def launch_service(*, name, handler, continue_during_rest=False, **options):
    """Construct a singleton ongoing behavior started by the profile."""
    return Behavior(
        name=name,
        execution=Execution(type="ongoing", handler=handler, continue_during_rest=continue_during_rest),
        activation=Activation(triggers=(LAUNCH,)),
        **options,
    )
