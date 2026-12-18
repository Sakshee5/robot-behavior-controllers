from ...schema.behavior import Behavior, Execution, Presentation
from ...schema.dependencies import Dependencies
from ..helpers.reminder_command import REMINDERS
from .handler import ListReminders

SPEC = Behavior(
    name="list_reminders",
    description="List messages, schedules, optional cues and cancellation IDs in order of next delivery.",
    execution=Execution(type="immediate", handler=ListReminders),
    dependencies=Dependencies(services=(REMINDERS,)),
    presentation=Presentation(group="Reminders"),
)
