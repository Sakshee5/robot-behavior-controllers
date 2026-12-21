"""Example of interruptible work that can lend its primary output."""

from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.lifecycle import BehaviorFailure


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
