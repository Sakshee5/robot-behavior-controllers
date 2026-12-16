from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.composition import Call, Condition, when
from ...schema.dependencies import shared_session
from ...schema.triggers import EXPLICIT, on_event


class Rest(BehaviorHandler):
    def prepare(self, arguments):
        self.mode = arguments["mode"]
        if self.mode == "sleep":
            self.manual = self.ctx.runtime.rest.booting_asleep and not self.ctx.sleep.in_window()
            if self.ctx.run.trigger != "event" or not (self.manual or self.ctx.sleep.due()) or "duration_s" in arguments:
                raise ValueError("Sleep is controlled by the bedtime schedule")
        elif not self.ctx.run.requested or "duration_s" not in arguments:
            raise ValueError("A nap requires a direct request and a duration")
        self.duration = arguments.get("duration_s")

    def start(self):
        self.ctx.sleep.begin_rest()
        self.ctx.runtime.rest.mode = "asleep"
        if self.mode == "nap":
            self.deadline = self.ctx.clock() + self.duration

    def poll(self):
        if self.mode == "nap" and self.ctx.clock() < self.deadline:
            return
        if self.mode == "sleep" and self.manual and not self.ctx.sleep.in_window():
            return
        # A nap overlapping bedtime continues without briefly reopening devices.
        if self.ctx.sleep.due():
            self.mode = "sleep"
            self.manual = False
            return
        return {"reason": "nap_completed" if self.mode == "nap" else "morning"}


SPEC = Behavior(
    "rest", handler=Rest,
    description=(
        "Take a requested nap with mode nap and duration_s in seconds. Camera and voice stop during rest. "
        "Waking starts a fresh conversation. The scheduler controls overnight sleep."
    ),
    triggers=(EXPLICIT, on_event("sleep_due", source="scheduler")),
    dependencies=(shared_session("rest_control"),),
    arguments={"type": "object", "additionalProperties": False, "properties": {
        "mode": {"type": "string", "enum": ["nap", "sleep"], "default": "nap"},
        "duration_s": {"type": "integer", "minimum": 1, "maximum": 86400, "examples": [900]},
    }, "anyOf": [{"required": ["duration_s"]}, {"properties": {"mode": {"const": "sleep"}}, "required": ["mode"]}]},
    setup=Call("droop"), cleanup=when(Condition("waking", lambda h: not h.ctx.runtime.closing), Call("neutral")),
    acquisition_timeout_s=15, cleanup_timeout_s=60,
    presentation={"title": "Take a nap", "group": "Rest"},
)
