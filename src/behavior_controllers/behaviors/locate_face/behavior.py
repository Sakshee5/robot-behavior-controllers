from ...schema.behavior import Behavior
from ..detect_face.behavior import FACE_PRECONDITIONS, FACES, FaceTarget


class LocateFace(FaceTarget):
    def poll(self):
        return self.scene.target()


SPEC = Behavior(
    "locate_face", "immediate", LocateFace,
    description="Return the normalized center of a single fresh frontal face.",
    dependencies=(FACES,),
    preconditions=FACE_PRECONDITIONS,
    configuration={"max_age_s": 0.35},
    result_schema={"type": "object", "required": ["x", "y", "aspect"]},
)
