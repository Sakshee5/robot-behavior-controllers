from .schema.contract import Behavior, Check, Failure, Handler


class Capture(Handler):
    def start(self):
        self.operation = self.ctx.start("capture_frame", {})

    def poll(self):
        if not self.ctx.finished(self.operation):
            return None
        result = self.operation.poll()["result"].copy()
        if not 0 <= self.ctx.clock() - result.pop("timestamp") <= self.rules["max_frame_age_s"]:
            raise Failure("stale_frame")
        return result


SPEC = Behavior("capture_frame", Capture, (
    Check("operations", "capture_frame", "timestamped-png.v1", "empty.v1", "read"),
), "immediate", rules={"max_frame_age_s": .2})
