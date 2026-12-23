from behavior_adapter import schemas

from ...schema.behavior import (
    Behavior,
    Execution,
    Interface,
    Presentation,
    Timeouts,
    seconds,
    settings,
)
from ...schema.dependencies import Dependencies, operation
from .handler import Capture

SPEC = Behavior(
    name="capture_frame",
    description="Return a fresh camera frame as a base64-encoded PNG. Reject stale frames.",
    execution=Execution(type="finite", handler=Capture),
    timeouts=Timeouts(execution_s=5),
    interface=Interface(
        result=schemas.png_result(timestamped=False),
        failures={"stale_frame": "The captured frame exceeded the freshness limit."},
    ),
    configuration=settings(max_frame_age_s=seconds(0.2)),
    dependencies=Dependencies(
        operations=(operation("capture_frame", output=schemas.TIMESTAMPED_PNG, access="read"),)
    ),
    presentation=Presentation(icon="camera", result_view="png"),
)
