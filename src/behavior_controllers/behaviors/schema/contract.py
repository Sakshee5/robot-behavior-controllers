"""Immutable declarations and the small lifecycle every handler implements."""
from dataclasses import dataclass, field


TRACK_RETENTION_S = 1.0


class Failure(Exception):
    def __init__(self, reason, detail=None):
        super().__init__(detail or reason)
        self.reason = reason


@dataclass(frozen=True)
class Check:
    kind: str
    name: str
    output: str = ""
    input: str = ""
    access: str = ""


@dataclass(frozen=True)
class Behavior:
    name: str
    handler: type
    startup_dependency_checks: tuple[Check, ...]
    execution: str
    start: str = "explicit"
    provides: str = ""
    ready_timeout_s: float = 0
    arguments: dict = field(default_factory=dict)
    rules: dict = field(default_factory=dict)
    lends: tuple[str, ...] = ()
    borrow_from: tuple[str, ...] = ()
    reuse: bool = False


class Handler:
    """prepare has no side effects. Only start/poll may use acquired outputs."""
    def __init__(self, context, spec):
        self.ctx = context
        self.rules = spec.rules
        self.operation = None

    def prepare(self, arguments):
        if arguments:
            raise ValueError("This behavior takes no arguments")

    def start(self):
        pass

    def poll(self):
        """Return None for active, a result dict for completion, or raise Failure."""
        return None

    def ready(self):
        return True

    def close(self):
        if self.operation is not None:
            self.operation.cancel()
            self.operation = None
