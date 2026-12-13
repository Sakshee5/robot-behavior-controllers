"""Forward a declared behavior's arguments to its same-named SDK operation."""

from .handler import BehaviorHandler


class SDKCapabilityHandler(BehaviorHandler):
    def __init__(self, context, spec):
        super().__init__(context, spec)
        self.name = spec.name

    def prepare(self, arguments):
        self.arguments = arguments
        return arguments

    def start(self):
        self.operation = self.ctx.start(self.name, self.arguments)

    def poll(self):
        state = self.operation.poll()
        if state["status"] == "completed":
            return state["result"]
        if state["status"] != "running":
            raise RuntimeError(state["status"])
