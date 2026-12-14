from ...schema.behavior import Behavior
from ..helpers.reminder_command import REMINDERS, ReminderCommand


class ListReminders(ReminderCommand):
    def poll(self):
        return {"reminders": self.reminders.listing()}


SPEC = Behavior(
    "list_reminders", "immediate", ListReminders,
    dependencies=(REMINDERS,),
    description="List reminder IDs and upcoming times.",
    presentation={"group": "Reminders"},
)
