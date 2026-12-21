from ...runtime.handler import BehaviorHandler


class Rest(BehaviorHandler):
    def prepare(self, arguments):
        self.mode = arguments["mode"]
        if self.mode == "sleep":
            self.manual = self.ctx.runtime.rest.booting_asleep and not self.ctx.sleep.in_window()
            if self.ctx.run.trigger != "event" or not (self.manual or self.ctx.sleep.due()) or "duration_s" in arguments:
                raise ValueError("Sleep is controlled by the bedtime schedule")
        elif not self.ctx.run.requested or "duration_s" not in arguments:
            raise ValueError("A nap requires an explicit or delegated request and a duration")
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
