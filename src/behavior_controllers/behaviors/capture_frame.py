from .schema.contract import Behavior, Check, Failure, Handler


class Capture(Handler):
    def start(self):
        stamp, frame = self.ctx.latest("camera.rgb")
        if not 0 <= self.ctx.clock() - stamp <= self.rules["max_frame_age_s"]:
            raise Failure("stale_frame")
        self.operation = self.ctx.start("capture_frame", {"frame": frame})

    def poll(self):
        if self.ctx.finished(self.operation):
            return self.operation.poll()["result"]


SPEC = Behavior("capture_frame", Capture, (
    Check("streams", "camera.rgb", "bgr8.v1", access="read"),
    Check("operations", "capture_frame", "png.v1", "checked-frame.v1", "read"),
), "immediate", rules={"max_frame_age_s": .2})
