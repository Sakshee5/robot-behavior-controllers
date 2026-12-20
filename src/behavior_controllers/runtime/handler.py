"""Handler hooks run on the controller thread and must return promptly."""

from copy import deepcopy

from ..schema.lifecycle import BehaviorFailure


class BehaviorHandler:
    def __init__(self, context, spec):
        self.ctx = context
        self.configuration = deepcopy(spec.configuration.values)
        self.operation = None

    def prepare(self, arguments):
        """Read-only validation. Return an identity key for reuse."""
        return arguments

    def refresh(self):
        """Refresh observations once before late preconditions, without changing the reuse key."""

    def start(self):
        pass

    def poll(self):
        """None means active. Return a dict (including {}) to complete."""
        return

    def ready(self):
        return True

    def close(self):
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
