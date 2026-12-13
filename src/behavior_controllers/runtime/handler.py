"""Handler hooks run on the controller thread and must return promptly."""


class BehaviorHandler:
    def __init__(self, context, spec):
        self.ctx = context
        self.configuration = spec.configuration
        self.operation = None

    def prepare(self, arguments):
        """Read-only validation. Return an identity key for reuse."""
        return arguments

    def start(self):
        pass

    def poll(self):
        """None means active. Return a dict (including {}) to complete."""
        return

    def ready(self):
        return True

    def close(self):
        if self.operation is not None:
            self.operation.cancel()
            self.operation = None
