from .schema.contract import Behavior, Check, Handler


class Acknowledge(Handler):
    def start(self):
        self.completed = 0
        self.operation = self.ctx.start("nod", {})

    def poll(self):
        if self.ctx.finished(self.operation):
            self.completed += 1
            if self.completed == self.rules["cycles"]:
                return {"cycles": self.completed}
            self.operation = self.ctx.start("nod", {})


SPEC = Behavior("acknowledge", Acknowledge, (
    Check("operations", "nod", "playback.v1", "empty.v1", "write"),
), "finite", rules={"cycles": 3}, borrow_from=("follow_object",))
