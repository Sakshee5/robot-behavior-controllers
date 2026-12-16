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
    description=(
        "Save a requested message once, at an interval or daily at local HH:MM. "
        "An optional cue can draw attention to a relevant object at delivery. Visibility is checked then."
    ),
    presentation={"group": "Reminders"},
)
