from ...runtime.sdk_capability_handler import SDKCapabilityHandler
from ...schema.behavior import Behavior
from ...schema.dependencies import DependencyCheck


SPEC = Behavior(
    name="neutral",
    execution="finite",
    handler=SDKCapabilityHandler,
    description="Return to the resting pose and hold it.",
    dependencies=(DependencyCheck("operations", "neutral", "playback.v1", "empty.v1", "write"),),
)
