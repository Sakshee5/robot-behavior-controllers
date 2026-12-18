from ..helpers.face_target import FaceTarget


class GreetPerson(FaceTarget):
    def start(self):
        self.operation = self.ctx.start("greet_image", self.scene.target())

    def poll(self):
        if self.ctx.finished(self.operation):
            return {}
