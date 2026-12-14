from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ..scheduler.reminders import CREATE, ID, fields


class ReminderCommand(BehaviorHandler):
    def prepare(self, arguments):
        if not self.ctx.run.requested:
            raise ValueError("Only requested reminder actions are allowed")
        if "scheduler" not in self.ctx.runtime.plan.entries:
            raise ValueError("Reminders require the scheduler")
        self.arguments = arguments


class Create(ReminderCommand):
    def poll(self):
        return self.ctx.reminders.create(self.arguments)


class List(ReminderCommand):
    def poll(self):
        return {"reminders": self.ctx.reminders.listing()}


class Cancel(ReminderCommand):
    def poll(self):
        return self.ctx.reminders.cancel(self.arguments["id"])


SPECS = (
    Behavior("set_reminder", "immediate", Create, arguments=CREATE,
             description="Schedule a requested reminder once, every interval or daily at local HH:MM.",
             presentation={"group": "Reminders"}),
    Behavior("list_reminders", "immediate", List, description="List reminder IDs and upcoming times.",
             presentation={"group": "Reminders"}),
    Behavior("cancel_reminder", "immediate", Cancel, arguments=fields({"id": ID}, ["id"]),
             description="Cancel the specified reminder.", presentation={"group": "Reminders"}),
)
