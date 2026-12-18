from ..helpers.object_target import ObjectTarget


class PointAtObject(ObjectTarget):
    def prepare(self, arguments):
        self.moved = False
        self.duration = arguments.get("duration_s")
        super().prepare(arguments)

    def start(self):
        self.operation = self.ctx.start("aim_light_at", self.target())
        self.moved = True
        self.until = None

    def poll(self):
        if self.until is None and self.ctx.finished(self.operation):
            self.until = self.ctx.clock() + self.duration
        if self.until is not None and self.ctx.clock() >= self.until:
            return {}
