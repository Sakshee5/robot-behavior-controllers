"""Send one absolute goal and hold the drive resource until navigation ends."""

from behavior_adapter import schemas

from ...runtime.sdk_capability_handler import SDKCapabilityHandler
from ...schema.behavior import Behavior, Execution, Interface, Presentation, Timeouts
from ...schema.dependencies import Dependencies, operation

DRIVE = operation("navigate_to", input="map-pose2d.v1", output=schemas.EMPTY, access="write")
GOAL_TIMEOUT_S = 300

SPEC = Behavior(
    name="navigate_to",
    description="Drive to a position in the map frame (metres) and finish at the requested yaw (radians).",
    execution=Execution(handler=SDKCapabilityHandler),
    interface=Interface(arguments=None, result={"type": "object", "additionalProperties": False}),
    dependencies=Dependencies(operations=(DRIVE,)),
    timeouts=Timeouts(execution_s=GOAL_TIMEOUT_S),
    presentation=Presentation(title="Navigate to", group="Navigation", icon="target"),
)
