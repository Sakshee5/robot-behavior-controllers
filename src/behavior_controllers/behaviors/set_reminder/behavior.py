from ...scheduling.reminders import CREATE, PUBLIC_RECORD
from ...schema.behavior import Behavior, Execution, Interface, Presentation
from ...schema.dependencies import Dependencies
from ..helpers.reminder_command import REMINDERS
from .handler import SetReminder

SPEC = Behavior(
    name="set_reminder",
    description="Save a requested message once, at an interval or daily at local HH:MM. "
    "An optional cue can draw attention to a relevant object at delivery. Visibility is checked then.",
    execution=Execution(type="immediate", handler=SetReminder),
    interface=Interface(arguments=CREATE, result=PUBLIC_RECORD),
    dependencies=Dependencies(services=(REMINDERS,)),
    presentation=Presentation(group="Reminders"),
)
