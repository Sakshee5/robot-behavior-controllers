from ...scheduling.reminders import PUBLIC_RECORD, fields
from ...schema.behavior import Behavior, Execution, Interface, Presentation
from ...schema.dependencies import Dependencies
from ..helpers.reminder_command import REMINDERS
from .handler import ListReminders

SPEC = Behavior(
    name="list_reminders",
    description="List messages, schedules, optional cues and cancellation IDs in order of next delivery.",
    execution=Execution(type="immediate", handler=ListReminders),
    interface=Interface(
        result=fields({"reminders": {"type": "array", "items": PUBLIC_RECORD}}, ["reminders"])
    ),
    dependencies=Dependencies(services=(REMINDERS,)),
    presentation=Presentation(group="Reminders", result_view="reminders"),
)
