"""One launch service coordinates independent policies on the controller thread."""

from ...scheduling.reminders import DUE, REMINDER_SERVICE, SCHEDULE, fields
from ...schema.behavior import Communication, Timeouts, launch_service, settings
from .handler import Scheduler
from .idle import IDLE_EVENT

SPEC = launch_service(
    name="scheduler",
    description="Schedule idle shifts, sleep and reminders. Send due notices independently of optional pointing.",
    handler=Scheduler,
    configuration=settings(routines={
        "type": "array", "default": [], "maxItems": 32, "uniqueItems": True,
        "items": fields({"behavior": {"type": "string"}, "arguments": {"type": "object"},
                         "schedule": SCHEDULE}, ["behavior", "schedule"]),
    }),
    continue_during_rest=True,
    communication=Communication(
        provides=REMINDER_SERVICE,
        emits={
            "idle_motion_due": IDLE_EVENT,
            "reminder_due": DUE,
            "sleep_due": {
                "type": "object",
                "required": ["mode"],
                "additionalProperties": False,
                "properties": {"mode": {"const": "sleep"}},
            },
        },
    ),
    timeouts=Timeouts(ready_s=1),
)
