from ...runtime.handler import BehaviorHandler
from ...schema.lifecycle import BehaviorFailure, FailureCategory


class Capture(BehaviorHandler):
    def start(self):
        self.operation = self.ctx.start("capture_frame", {})

    def poll(self):
        state = self.operation.poll()
        if state["status"] == "running":
            return None
        if state["status"] != "completed":
            raise BehaviorFailure("execution_failed", state["status"])
        result = state["result"].copy()
        if not 0 <= self.ctx.clock() - result.pop("timestamp") <= self.configuration["max_frame_age_s"]:
            raise BehaviorFailure("stale_frame", category=FailureCategory.POSTCONDITION)
        return result
