"""Allow explicitly listed robot skills to run alongside composed behaviors."""

from ..runtime.handler import BehaviorHandler
from ..schema.behavior import Behavior
from ..schema.dependencies import DependencyCheck


class Capability(BehaviorHandler):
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


def with_capabilities(catalog, providers):
    result = dict(catalog)
    for provider in providers:
        for name, op in provider.describe()["operations"].items():
            if "parameters" not in op or name in result:
                continue
            # The resolver retains the individual claims, including mixed reads and writes.
            access = "write" if "write" in op["claims"].values() else "read"
            check = DependencyCheck("operations", name, op["output"], op["input"], access)
            result[name] = Behavior(
                name,
                "finite",
                Capability,
                dependencies=(check,),
                arguments=op["parameters"],
                description=op.get("description", ""),
            )
    return result
