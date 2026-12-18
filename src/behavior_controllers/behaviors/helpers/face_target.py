"""Shared targeting checks for a single visible face."""

from ...runtime.handler import BehaviorHandler
from ...schema.composition import Condition
from ...schema.dependencies import ready

FACE_SCENE = "face-scene.v1"
FACES = ready("detect_face", FACE_SCENE)


class FaceTarget(BehaviorHandler):
    def prepare(self, arguments):
        self.refresh()

    def refresh(self):
        self.scene = self.ctx.output("detect_face")


FACE_PRECONDITIONS = (
    Condition(
        "stale_face",
        lambda h: 0 <= h.ctx.clock() - h.scene.timestamp <= h.configuration["max_age_s"],
        check_at=("validation", "before_execution"),
    ),
    Condition(
        "face_unavailable", lambda h: bool(h.scene.targets), check_at=("validation", "before_execution")
    ),
    Condition(
        "ambiguous_face",
        lambda h: len(h.scene.targets) == 1,
        check_at=("validation", "before_execution"),
    ),
)
