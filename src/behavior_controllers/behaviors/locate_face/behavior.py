from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ..detect_face.behavior import FACES


class LocateFace(BehaviorHandler):
    def poll(self):
        return self.ctx.output("detect_face").target(self.ctx.clock(), self.configuration["max_age_s"])


SPEC = Behavior(
    "locate_face", "immediate", LocateFace,
    description="Return the normalized center of a single fresh frontal face.",
    dependencies=(FACES,),
    configuration={"max_age_s": 0.35},
    result_schema={"type": "object", "required": ["x", "y", "aspect"]},
)
