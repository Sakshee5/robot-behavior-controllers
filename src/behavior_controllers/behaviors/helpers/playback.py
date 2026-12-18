"""Shared declarations for the lamp adapter's playback operations."""

from dataclasses import replace

from ...runtime.handler import BehaviorHandler
from ...runtime.sdk_capability_handler import SDKCapabilityHandler
from ...schema.behavior import Behavior, Execution, Interface
from ...schema.dependencies import Dependencies, operation


def playback(name, *, input="empty.v1", availability="required", acquisition="required"):
    return operation(
        name,
        input=input,
        output="playback.v1",
        access="write",
        availability=availability,
        acquisition=acquisition,
    )


def playback_behavior(name, *, dependencies=None, input="empty.v1", **options):
    """Expose a same-named SDK playback with optional extra dependencies."""
    if input != "empty.v1":
        # Resolve exact pass-through parameters from the manifest.
        options.setdefault("interface", Interface(arguments=None))
    dependencies = dependencies or Dependencies()
    return Behavior(
        name=name,
        execution=Execution(handler=SDKCapabilityHandler),
        dependencies=replace(
            dependencies, operations=(*dependencies.operations, playback(name, input=input))
        ),
        **options,
    )


class RepeatPlayback(BehaviorHandler):
    def __init__(self, context, spec):
        super().__init__(context, spec)
        self.name = spec.dependencies.operations[0].name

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
    arguments = {"type": "object", "additionalProperties": False}
    if adjustable:
        arguments["properties"] = {
            "cycles": {"type": "integer", "minimum": 1, "maximum": 1000, "examples": [3]},
        }
    return Behavior(
        name=name,
        execution=Execution(handler=RepeatPlayback),
        dependencies=Dependencies(operations=(playback(operation_name),)),
        configuration={"cycles": 3},
        interface=Interface(
            arguments=arguments,
            result={"type": "object", "required": ["cycles"], "properties": {"cycles": {"type": "integer"}}},
        ),
        **options,
    )
