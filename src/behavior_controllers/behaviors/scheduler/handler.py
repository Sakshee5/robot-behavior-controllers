from ...runtime.handler import BehaviorHandler
from .idle import IdlePolicy


class Scheduler(BehaviorHandler):
    def start(self):
        self.output = self.ctx.reminders
        self.idle = IdlePolicy()
        self.retry_at = 0

    def poll(self):
        ctx = self.ctx
        if not ctx.accepting_requests:
            return
        rt = ctx.runtime
        bedtime = rt.rest.booting_asleep or ctx.sleep.due()
        awake = rt.rest.mode == "awake" and not bedtime
        if bedtime and rt.rest.mode == "awake" and ctx.clock() >= self.retry_at:
            self.retry_at = ctx.clock() + 5
            ctx.emit("sleep_due", {"mode": "sleep"})
        for notice in self.output.advance(awake):
            ctx.emit("reminder_due", notice)
            rt.notices.append(dict(notice, occurred_at=self.output.clock()))
            del rt.notices[:-16]
            if "cue" in notice and "point_at_object" in ctx.commands():
                cue = notice["cue"]
                ctx.request("point_at_object", {"object": cue["object"], "duration_s": cue.get("duration_s", 3)},
                            notice["id"], requested=False)
        if awake:
            self.idle.tick(ctx)
