from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.dependencies import DependencyCheck
from ...schema.resources import ResourcePolicy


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
    "finite",
    Acknowledge,
    presentation={"icon": "check"},
    description="Nod the shade three times in acknowledgment.",
    dependencies=(DependencyCheck("operations", "nod", "playback.v1", "empty.v1", "write"),),
    configuration={"cycles": 3},
    resources=ResourcePolicy(borrows_from=("follow_object",)),
    result_schema={"type": "object", "required": ["cycles"], "properties": {"cycles": {"type": "integer"}}},
)
