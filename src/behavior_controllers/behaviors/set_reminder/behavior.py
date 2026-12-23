from ...scheduling.reminders import CUE, MESSAGE, PUBLIC_RECORD, SCHEDULE, fields
from ...schema.behavior import Behavior, Execution, Interface, Presentation
from ...schema.dependencies import Dependencies
from ..helpers.reminder_command import REMINDERS
from .handler import SetReminder

SPEC = Behavior(
    name="set_reminder",
    description="Save the requested words separately from scheduling instructions. Use seconds for a delay "
                "or interval and local HH:MM for daily reminders. Confirm the returned schedule.",
    execution=Execution(type="immediate", handler=SetReminder),
    interface=Interface(
        arguments=fields({
            "message": {**MESSAGE, "description": "Only the words to deliver."},
            "schedule": SCHEDULE,
            "cue": {
                **CUE,
                "x-requires-delegate": [REMINDERS.name, CUE["properties"]["type"]["const"]],
                "description": (
                    "Point only at delivery, if one fresh match and motion are available. Honor a requested "
                    "target or infer one supported object when it clearly helps with the task. The object "
                    "need not be visible now. Omit for speech only, stillness or an uncertain association."
                ),
            },
        }, ["message", "schedule"]),
        result=PUBLIC_RECORD,
    ),
    dependencies=Dependencies(services=(REMINDERS,)),
    presentation=Presentation(group="Reminders", form="reminder", result_view="reminder_set"),
)
