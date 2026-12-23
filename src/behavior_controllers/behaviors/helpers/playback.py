"""Shared declarations for a robot adapter's playback operations."""

from dataclasses import replace

from behavior_adapter import schemas

from ...runtime.handler import BehaviorHandler
from ...runtime.sdk_capability_handler import SDKCapabilityHandler
from ...schema.behavior import (
    Behavior,
    Execution,
    Interface,
    Timeouts,
    seconds,
    settings,
)
from ...schema.dependencies import Dependencies, operation
from ...schema.lifecycle import BehaviorFailure, FailureCategory


def speaker_output():
    """Reserve the same output for spoken replies and music."""
    return operation("stream_audio", output=schemas.AUDIO_STREAM, access="write", metadata=schemas.audio_metadata())


def playback(name, *, input=schemas.EMPTY, availability="required", acquisition="required"):
    return operation(
        name,
        input=input,
        output=schemas.PLAYBACK,
        access="write",
        availability=availability,
        acquisition=acquisition,
    )


def playback_behavior(name, *, dependencies=None, input=schemas.EMPTY, failures=None, **options):
    """Expose a same-named SDK playback with optional extra dependencies."""
    interface = Interface(
        failures=failures or {},
        result=schemas.playback_result(name),
    )
    if input != schemas.EMPTY:
        interface = replace(interface, arguments=None)
    options.setdefault("interface", interface)
    options.setdefault("timeouts", Timeouts(execution_s=20))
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
        self.start_cycle()

    def start_cycle(self):
        self.deadline = self.ctx.clock() + self.configuration["cycle_timeout_s"]
        self.operation = self.ctx.start(self.name, {})

    def poll(self):
        if self.ctx.finished(self.operation):
            self.completed += 1
            if self.completed == self.cycles:
                return {"cycles": self.completed}
            self.start_cycle()
        elif self.ctx.clock() >= self.deadline:
            raise BehaviorFailure("cycle_timeout", category=FailureCategory.TIMEOUT)


def repeated(name, operation_name, *, adjustable=False, **options):
    cycles = {"type": "integer", "minimum": 1, "maximum": 1000}
    arguments = {"type": "object", "additionalProperties": False}
    if adjustable:
        arguments["properties"] = {
            "cycles": {**cycles, "examples": [3]},
        }
    return Behavior(
        name=name,
        execution=Execution(handler=RepeatPlayback),
        dependencies=Dependencies(operations=(playback(operation_name),)),
        configuration=settings(cycles={**cycles, "default": 3}, cycle_timeout_s=seconds(15)),
        interface=Interface(
            arguments=arguments,
            failures={"cycle_timeout": "One repetition did not finish within its time limit."},
            result={"type": "object", "required": ["cycles"], "properties": {"cycles": cycles}},
        ),
        **options,
    )
