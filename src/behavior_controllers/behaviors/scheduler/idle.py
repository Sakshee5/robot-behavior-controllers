"""One idle opportunity per uninterrupted interval of free motion."""

from dataclasses import replace
from random import randint


def idle_period(ctx):
    entry = ctx.runtime.plan.entries.get("idle_motion")
    if entry is None:
        return None
    periods = [ctx.free_period(key) for key, access in entry.bindings["idle_shift"].claims.items()
               if access == "write"]
    if not periods or None in periods:
        return None
    # Any release changes the generation, even if two outputs were released in the same tick.
    latest = max(periods, key=lambda period: period.since)
    return replace(latest, generation=sum(p.generation for p in periods))


IDLE_EVENT = {
    "type": "object", "additionalProperties": False, "required": ["duration_s", "generation"],
    "properties": {
        "duration_s": {"type": "integer", "minimum": 5, "maximum": 10},
        "generation": {"type": "integer", "minimum": 0},
    },
}


class IdlePolicy:
    def __init__(self):
        self.period = None

    def tick(self, ctx):
        period = idle_period(ctx)
        if period is None:
            return
        if period != self.period:
            self.period = period
            self.due = period.since + (randint(30, 60) if period.previous == "idle_motion" else 60)
        if self.due is not None and ctx.clock() >= self.due:
            self.due = None
            ctx.emit("idle_motion_due", {"duration_s": randint(5, 10), "generation": period.generation})
