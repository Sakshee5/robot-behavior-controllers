from ...scheduling.reminders import CREATE
from ...schema.behavior import Behavior
from ..helpers.reminder_command import REMINDERS
from .handler import SetReminder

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
