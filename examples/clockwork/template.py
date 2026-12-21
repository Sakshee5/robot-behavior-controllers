"""Copy this one behavior. Its progress is measured in work ticks, independent of wall time."""

from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import (
    Activation, Behavior, Concurrency, Execution, Interface, Lifecycle, Timeouts, settings,
)
from behavior_controllers.schema.composition import Condition
from behavior_controllers.schema.dependencies import Dependencies, operation
from behavior_controllers.schema.lifecycle import BehaviorFailure
from behavior_controllers.schema.triggers import EXPLICIT


class Template(BehaviorHandler):
    """Drive one required output, optionally accompanied by an independent effect."""

    def prepare(self, arguments):
        self.limit = arguments.get("ticks", self.configuration["ticks"])
        self.progress = 0
        self.lent = set()
        return self.limit  # Reuse only runs with the same goal.

    def refresh(self):
        self.available = self.ctx.available("turn")

    def start(self):
        self.operation = self.ctx.start("turn", {})

    def poll(self):
        # Polling continues during a loan. Keep checking observations, but don't
        # count ticks without the drive or use an operation that was stopped.
        if self.lent:
            return None
        if self.operation is None:
            self.operation = self.ctx.start("turn", {})
        if self.ctx.finished(self.operation):
            raise BehaviorFailure("drive_stopped")
        self.progress += 1
        if self.limit and self.progress >= self.limit:
            return {"ticks": self.progress}
        if self.ctx.available("shine"):
            self.ctx.try_start("shine", {})

    def suspend(self, resources):
        self.stop_operation()
        self.lent.update(resources)

    def resume(self, resources):
        self.lent.difference_update(resources)  # Reopen on the next poll, even after rollback.

    # Inherited close() stops self.operation on success, failure and cancellation.
    # The controller releases optional operations before calling close().


TURN = operation("turn", output="motion.v1", access="write")
SHINE = operation("shine", output="light.v1", access="write", availability="optional", acquisition="optional")

SPEC = Behavior(
    name="wind",
    description="Turn the clockwork key for a number of ticks. Zero runs until stopped.",
    activation=Activation(triggers=(EXPLICIT,)),
    execution=Execution(type="ongoing", handler=Template),
    configuration=settings(ticks={"type": "integer", "minimum": 0, "default": 0}),
    interface=Interface(
        arguments={"type": "object", "additionalProperties": False,
                   "properties": {"ticks": {"type": "integer", "minimum": 0}}},
        result={"type": "object", "required": ["ticks"],
                "properties": {"ticks": {"type": "integer", "minimum": 1}}},
    ),
    dependencies=Dependencies(operations=(TURN, SHINE)),
    concurrency=Concurrency(policy="reuse"),
    lifecycle=Lifecycle(
        preconditions=(Condition("drive_missing", lambda h: h.available, check_at=("before_execution",)),),
        invariants=(Condition("invalid_progress", lambda h: h.progress >= 0),),
        postconditions=(Condition("drive_still_open", lambda h: h.operation is None),),
    ),
    timeouts=Timeouts(acquisition_s=2, cleanup_s=2),
)
