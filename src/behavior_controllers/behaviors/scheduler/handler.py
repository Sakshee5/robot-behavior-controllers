from ...runtime.handler import BehaviorHandler
from ...scheduling.reminders import Reminders
from .idle import IdlePolicy


class Scheduler(BehaviorHandler):
    def start(self):
        root = self.ctx.data_dir
        path = root / f"{self.ctx.profile_name}.reminders.json" if root else None
        self.output = Reminders(self.ctx.wall_clock, path)
        self.idle = IdlePolicy()
        self.retry_at = 0

    def poll(self):
        ctx = self.ctx
        if not ctx.accepting_requests:
            return
        bedtime = ctx.booting_asleep or ctx.sleep.due()
        awake = ctx.device_mode == "awake" and not bedtime
        if bedtime and ctx.device_mode == "awake" and ctx.clock() >= self.retry_at:
            self.retry_at = ctx.clock() + 5
            ctx.emit("sleep_due", {"mode": "sleep"})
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
