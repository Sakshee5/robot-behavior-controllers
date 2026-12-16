from ...scheduling.reminders import ID, fields
from ...schema.behavior import Behavior
from ..helpers.reminder_command import REMINDERS, ReminderCommand


class CancelReminder(ReminderCommand):
    def poll(self):
        return self.reminders.cancel(self.arguments["id"])


SPEC = Behavior(
    "cancel_reminder", "immediate", CancelReminder,
    arguments=fields({"id": ID}, ["id"]),
    dependencies=(REMINDERS,),
    description="Cancel by ID from list_reminders. Cancelling a repeat ends all future occurrences.",
    presentation={"group": "Reminders"},
)
