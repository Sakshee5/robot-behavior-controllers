from behavior_adapter.schemas.validation import validate_payload

from ...runtime.handler import BehaviorHandler
from ...scheduling.reminders import Reminders, first_due, following_due
from .idle import IdlePolicy


class Scheduler(BehaviorHandler):
    @staticmethod
    def validate_plan(entry, plan):
        for routine in entry.spec.configuration.values["routines"]:
            name = routine["behavior"]
            if name not in entry.delegates:
                raise ValueError(f"Scheduler routine requires delegation to {name}")
            spec = plan.entries[name].spec
            if spec.execution.type != "finite" or spec.execution.controls_rest:
                raise ValueError(f"Scheduler routine requires a finite action: {name}")
            validate_payload(spec.interface.arguments, routine.get("arguments", {}), defaults=True)

    def start(self):
        root = self.ctx.data_dir
        path = root / f"{self.ctx.profile_name}.reminders.json" if root else None
        self.output = Reminders(self.ctx.wall_clock, path)
        self.idle = IdlePolicy()
        self.retry_at = 0
        now = self.ctx.wall_clock()
        self.deadlines = [first_due(row["schedule"], now) for row in self.configuration["routines"]]

    def routines(self, awake):
        # Only profile authors can schedule actions. Skip missed movement even
        # for one-off routines, unlike reminders which can be read after wake.
        now = self.ctx.wall_clock()
        for index, row in enumerate(self.configuration["routines"]):
            deadline = self.deadlines[index]
            if deadline is None or deadline > now:
                continue
            self.deadlines[index] = following_due(row["schedule"], deadline, now)
            if awake:
                self.ctx.request(row["behavior"], row.get("arguments", {}), f"routine-{index}-{deadline}")

    def poll(self):
        ctx = self.ctx
        if not ctx.accepting_requests:
            return
        bedtime = ctx.booting_asleep or ctx.sleep.due()
        awake = ctx.can_trigger_actions and not bedtime
        if bedtime and ctx.can_trigger_actions and ctx.clock() >= self.retry_at:
            self.retry_at = ctx.clock() + 5
            ctx.emit("sleep_due", {"mode": "sleep"})
        self.routines(awake)
        for notice in self.output.advance(awake):
            ctx.emit("reminder_due", notice)
            ctx.notify(dict(notice, occurred_at=self.output.clock()))
            if "cue" in notice:
                arguments = notice["cue"].copy()
                target = arguments.pop("type")
                if target in ctx.commands():
                    ctx.request(target, arguments, notice["id"])
        if awake:
            self.idle.tick(ctx)
