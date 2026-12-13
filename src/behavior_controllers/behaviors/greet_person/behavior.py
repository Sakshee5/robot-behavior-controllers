from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.triggers import EXPLICIT, on_event
from ..detect_face.behavior import FACES
from ..playback import playback


class GreetPerson(BehaviorHandler):
    def target(self):
        return self.ctx.output("detect_face").target(self.ctx.clock(), self.configuration["max_age_s"])

    def prepare(self, arguments):
        self.target()  # Do not displace another owner for an invalid target.

    def start(self):
        self.operation = self.ctx.start("greet_image", self.target())

    def poll(self):
        if self.ctx.finished(self.operation):
            return {}


SPEC = Behavior(
    "greet_person", handler=GreetPerson,
    description="Turn toward one fresh face, blink and settle back at neutral.",
    triggers=(EXPLICIT, on_event("face_alert", source="detect_face")),
    dependencies=(FACES, playback("greet_image", input="image-point.v1")),
    configuration={"max_age_s": 1.0},
)
