"""Forward a declared behavior's arguments to its same-named SDK operation."""

from .handler import BehaviorHandler


class SDKCapabilityHandler(BehaviorHandler):
    def __init__(self, context, spec):
        super().__init__(context, spec)
        self.name = spec.name
        self.committed = False

    def prepare(self, arguments):
        self.arguments = arguments
        return arguments

    def start(self):
        self.operation = self.ctx.start(self.name, self.arguments)

    def poll(self):
        state = self.operation.poll()
        self.committed = state["status"] == "running" and state.get("committed", False)
        if state["status"] == "completed":
            return state["result"]
        if state["status"] != "running":
            raise RuntimeError(state["status"])

    def ready_to_close(self):
        # Only poll after commitment. Polling a preparatory operation could
        # dispatch the very command the caller is trying to cancel.
        if self.committed:
            self.poll()
        return not self.committed
