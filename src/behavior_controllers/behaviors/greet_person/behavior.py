from ...runtime.lifecycle import check
from ...schema.behavior import Behavior
from ...schema.triggers import EXPLICIT, on_event
from ..helpers.face_target import FACE_PRECONDITIONS, FACES, FaceTarget
from ..helpers.playback import playback


class GreetPerson(FaceTarget):
    def start(self):
        # Motion may have taken time to acquire. Check the latest scene before aiming.
        self.scene = self.ctx.output("detect_face")
        check(FACE_PRECONDITIONS, self)
        self.operation = self.ctx.start("greet_image", self.scene.target())

    def poll(self):
        if self.ctx.finished(self.operation):
            return {}


SPEC = Behavior(
    "greet_person", handler=GreetPerson,
    description="Turn toward a person, blink a welcome and return to neutral. Requires one fresh face detection.",
    triggers=(EXPLICIT, on_event("face_alert", source="detect_face")),
    dependencies=(FACES, playback("greet_image", input="image-point.v1")),
    preconditions=FACE_PRECONDITIONS,
    configuration={"max_age_s": 1.0},
)
