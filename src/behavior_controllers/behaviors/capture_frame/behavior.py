from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.dependencies import operation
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


SPEC = Behavior(
    "capture_frame",
    "immediate",
    Capture,
    presentation={"icon": "camera"},
    description="Return a fresh camera frame as a base64-encoded PNG. Reject stale frames.",
    dependencies=(
        operation("capture_frame", output="timestamped-png.v1", access="read"),
    ),
    result_schema={"type": "object", "required": ["mime_type", "data_base64"]},
    configuration={"max_frame_age_s": 0.2},
)
