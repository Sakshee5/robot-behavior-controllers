"""Run a published SDK operation as a behavior with the same name."""

from ..schema.behavior import Behavior
from ..schema.dependencies import DependencyCheck
from ..schema.triggers import CHILD, EXPLICIT, SCHEDULED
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


def with_capabilities(catalog, providers, names):
    """Unlisted operations can only run as declared children of enabled behaviors."""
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
                SDKCapabilityHandler,
                triggers=(EXPLICIT, SCHEDULED, CHILD) if name in names else (CHILD,),
                dependencies=(check,),
                arguments=op["parameters"],
                description=op.get("description", ""),
                presentation=op.get("presentation", {}),
            )
    return result
