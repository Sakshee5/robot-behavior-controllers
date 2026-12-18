"""One launch service coordinates independent policies on the controller thread."""
from ...scheduling.reminders import DUE, REMINDER_SERVICE
from ...schema.behavior import launch_service
from .handler import Scheduler
from .idle import IDLE_EVENT

SPEC = launch_service(
    "scheduler", Scheduler, ready_timeout_s=1,
    description="Schedule idle shifts, sleep and reminders. Send due notices independently of optional pointing.",
    provides=REMINDER_SERVICE,
    delegates=("point_at_object",),
    emits={"idle_motion_due": IDLE_EVENT, "reminder_due": DUE,
           "sleep_due": {"type": "object", "required": ["mode"], "additionalProperties": False,
                         "properties": {"mode": {"const": "sleep"}}}},
)
