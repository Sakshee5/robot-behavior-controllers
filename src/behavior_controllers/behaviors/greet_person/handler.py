from ...runtime.lifecycle import check
from ..helpers.face_target import FACE_PRECONDITIONS, FaceTarget


class GreetPerson(FaceTarget):
    def start(self):
        # Motion may have taken time to acquire. Check the latest scene before aiming.
        self.scene = self.ctx.output("detect_face")
        check(FACE_PRECONDITIONS, self)
        self.operation = self.ctx.start("greet_image", self.scene.target())

    def poll(self):
        if self.ctx.finished(self.operation):
            return {}
