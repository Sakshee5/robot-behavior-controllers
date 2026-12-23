from ...scheduling.reminders import ID, fields
from ...schema.behavior import Behavior, Execution, Interface, Presentation
from ...schema.dependencies import Dependencies
from ..helpers.reminder_command import REMINDERS
from .handler import CancelReminder

SPEC = Behavior(
    name="cancel_reminder",
    description="Cancel by ID from list_reminders. Cancelling a repeat ends all future occurrences.",
    execution=Execution(type="immediate", handler=CancelReminder),
    interface=Interface(arguments=fields({"id": ID}, ["id"]), result=fields({"id": ID}, ["id"])),
    dependencies=Dependencies(services=(REMINDERS,)),
    presentation=Presentation(group="Reminders", form="cancel_reminder"),
)
