from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.dependencies import DependencyCheck
from ...schema.lifecycle import BehaviorFailure, FailureCategory


class Capture(BehaviorHandler):
    def start(self):
        self.operation = self.ctx.start("capture_frame", {})

    def poll(self):
        if not self.ctx.finished(self.operation):
            return None
        result = self.operation.poll()["result"].copy()
        if not 0 <= self.ctx.clock() - result.pop("timestamp") <= self.configuration["max_frame_age_s"]:
            raise BehaviorFailure("stale_frame", category=FailureCategory.POSTCONDITION)
        return result


SPEC = Behavior(
    "capture_frame",
    "immediate",
    Capture,
    presentation={"icon": "camera"},
    description="Capture the current camera frame as a PNG.",
    dependencies=(
        DependencyCheck("operations", "capture_frame", "timestamped-png.v1", "empty.v1", "read"),
    ),
    result_schema={"type": "object", "required": ["mime_type", "data_base64"]},
    configuration={"max_frame_age_s": 0.2},
)
