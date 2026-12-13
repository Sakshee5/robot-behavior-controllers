from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ..playback import playback


class Acknowledge(BehaviorHandler):
    def start(self):
        self.completed = 0
        self.operation = self.ctx.start("nod", {})

    def poll(self):
        if self.ctx.finished(self.operation):
            self.completed += 1
            if self.completed == self.configuration["cycles"]:
                return {"cycles": self.completed}
            self.operation = self.ctx.start("nod", {})


SPEC = Behavior(
    "acknowledge",
    handler=Acknowledge,
    presentation={"icon": "check"},
    description="Nod the shade three times in acknowledgment.",
    dependencies=(playback("nod"),),
    configuration={"cycles": 3},
    result_schema={"type": "object", "required": ["cycles"], "properties": {"cycles": {"type": "integer"}}},
)
