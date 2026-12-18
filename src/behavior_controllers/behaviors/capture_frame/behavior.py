from ...schema.behavior import Behavior
from ...schema.dependencies import operation
from .handler import Capture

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
