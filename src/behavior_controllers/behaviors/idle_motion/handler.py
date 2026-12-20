from ...runtime.handler import BehaviorHandler
from ..scheduler.idle import idle_period


class IdleMotion(BehaviorHandler):
    def prepare(self, arguments):
        self.generation = arguments["generation"]
        self.seconds = arguments["duration_s"]

    def still_idle(self):
        period = idle_period(self.ctx)
        return period is not None and period.generation == self.generation

    def start(self):
        self.operation = self.ctx.start("idle_shift", {"duration_s": self.seconds})

    def poll(self):
        if self.ctx.finished(self.operation):
            return {}
