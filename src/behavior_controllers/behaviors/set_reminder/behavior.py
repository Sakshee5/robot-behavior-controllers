from ...scheduling.reminders import CREATE
from ...schema.behavior import Behavior
from ..helpers.reminder_command import REMINDERS, ReminderCommand


class SetReminder(ReminderCommand):
    def poll(self):
        return self.reminders.create(self.arguments)


SPEC = Behavior(
    "set_reminder", "immediate", SetReminder,
    arguments=CREATE,
    dependencies=(REMINDERS,),
    description="Schedule a requested reminder once, every interval or daily at local HH:MM.",
    presentation={"group": "Reminders"},
)
