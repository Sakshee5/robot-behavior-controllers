from ...schema.behavior import Behavior, Execution, Interface, Presentation, seconds, settings
from ...schema.dependencies import Dependencies, operation
from .handler import Capture

SPEC = Behavior(
    name="capture_frame",
    description="Return a fresh camera frame as a base64-encoded PNG. Reject stale frames.",
    execution=Execution(type="immediate", handler=Capture),
    interface=Interface(
        result={
            "type": "object",
            "required": ["mime_type", "data_base64"],
            "properties": {
                "mime_type": {"const": "image/png"},
                "data_base64": {"type": "string", "minLength": 1},
            },
        },
        failures={"stale_frame": "The captured frame exceeded the freshness limit."},
    ),
    configuration=settings(max_frame_age_s=seconds(0.2)),
    dependencies=Dependencies(
        operations=(operation("capture_frame", output="timestamped-png.v1", access="read"),)
    ),
    presentation=Presentation(icon="camera"),
)
