"""Shared declarations for the lamp adapter's playback operations."""

from ...runtime.handler import BehaviorHandler
from ...runtime.sdk_capability_handler import SDKCapabilityHandler
from ...schema.behavior import Behavior
from ...schema.dependencies import operation


def playback(name, *, input="empty.v1", availability="required", acquisition="required"):
    return operation(name, input=input, output="playback.v1", access="write",
                     availability=availability, acquisition=acquisition)


def playback_behavior(name, *, dependencies=(), input="empty.v1", **options):
    """Expose a same-named SDK playback with optional extra dependencies."""
    if input != "empty.v1":
        options.setdefault("arguments", None)  # Resolve exact pass-through parameters from the manifest.
    return Behavior(
        name=name, handler=SDKCapabilityHandler,
        dependencies=(*dependencies, playback(name, input=input)), **options,
    )


class RepeatPlayback(BehaviorHandler):
    def __init__(self, context, spec):
        super().__init__(context, spec)
        self.name = spec.dependencies[0].name

    def prepare(self, arguments):
        self.cycles = arguments.get("cycles", self.configuration["cycles"])

    def start(self):
        self.completed = 0
        self.operation = self.ctx.start(self.name, {})

    def poll(self):
        if self.ctx.finished(self.operation):
            self.completed += 1
            if self.completed == self.cycles:
                return {"cycles": self.completed}
            self.operation = self.ctx.start(self.name, {})


def repeated(name, operation_name, *, adjustable=False, **options):
    if adjustable:
        options["arguments"] = {
            "type": "object", "additionalProperties": False,
            "properties": {"cycles": {"type": "integer", "minimum": 1, "maximum": 1000, "examples": [3]}},
        }
    return Behavior(
        name, handler=RepeatPlayback, dependencies=(playback(operation_name),),
        configuration={"cycles": 3},
        result_schema={"type": "object", "required": ["cycles"], "properties": {"cycles": {"type": "integer"}}},
        **options,
    )
