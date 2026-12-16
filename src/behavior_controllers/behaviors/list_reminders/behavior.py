from ...schema.behavior import Behavior
from ..helpers.reminder_command import REMINDERS, ReminderCommand


class ListReminders(ReminderCommand):
    def poll(self):
        return {"reminders": self.reminders.listing()}


SPEC = Behavior(
    "list_reminders", "immediate", ListReminders,
    dependencies=(REMINDERS,),
    description="List messages, schedules, optional cues and cancellation IDs in order of next delivery.",
    presentation={"group": "Reminders"},
)
