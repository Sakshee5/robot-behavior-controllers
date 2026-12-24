"""Per-invocation contract. Hooks are synchronous and must return promptly.

The controller owns cancellation and exit. Only device-wide rest may call
close() off-loop, after pausing that worker. A wake reuses the same instance.
"""

from abc import abstractmethod
from concurrent.futures import Future
from copy import deepcopy
from typing import Protocol, runtime_checkable

from ..schema.lifecycle import BehaviorFailure


@runtime_checkable
class Lender(Protocol):
    """Optional structural interface, required only for a declared lender."""

    @abstractmethod
    def suspend(self, resources: frozenset[str]) -> bool | None:
        """Stop the affected writes. Return False to retry while awaiting confirmation."""
        ...

    @abstractmethod
    def resume(self, resources: frozenset[str]) -> None:
        """Restore these keys after return or rollback. ctx.lent_resources lists outstanding loans."""
        ...


class BehaviorHandler:
    """Override only the hooks you need. Producers expose their live value as output."""

    output: object

    @staticmethod
    def validate_plan(entry, plan):
        """Check cross-behavior settings once all dependencies and permissions are resolved."""


    def __init__(self, context, spec):
        self.ctx = context
        self.configuration = deepcopy(spec.configuration.values)
        self.operation = None

    def prepare(self, arguments: dict) -> object:
        """Read-only validation and reuse key. Rejected or reused candidates get no close()."""
        return arguments

    def refresh(self) -> None:
        """Refresh observations once before late preconditions, without changing the reuse key."""

    def start(self) -> None:
        """Start after acquisition and setup. Pausable services can restart after close()."""

    def poll(self) -> dict | None:
        """Also called while lending. Return None to continue, a dict to finish, or raise to fail."""
        return None

    def ready(self) -> bool:
        """Report launch-service readiness at startup, after wake and for dependents."""
        return True

    def ready_to_close(self) -> bool:
        """Return False to poll committed work again next tick before starting teardown."""
        return True

    def close(self) -> Future | None:
        """Start teardown once per finalization. Return a Future if the stop is asynchronous."""
        self.stop_operation()

    def stop_operation(self):
        """Stop the adapter handle while preserving the handler's other state."""
        if self.operation is not None:
            try:
                self.operation.cancel()
            except Exception as exc:
                if self.ctx.runtime.resources.transferring:
                    raise BehaviorFailure("relinquish_failed", str(exc)) from exc
                raise
            self.operation = None
