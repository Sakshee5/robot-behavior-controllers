"""Shared targeting for visible objects."""

from ...runtime.handler import BehaviorHandler
from ...schema.composition import Condition
from ...schema.dependencies import ready
from ...schema.lifecycle import BehaviorFailure
from ...schema.objects import TRACKABLE
from ..detect_objects.model import confidence_summary


def visible_matches(scene, label):
    return [t for t in scene.tracks if t.seen == scene.timestamp and t.box.label == label]


def missing_target(scene, label):
    visible = sorted({t.box.label for t in scene.tracks if t.seen == scene.timestamp})
    detail = f"Detected {', '.join(visible)}." if visible else "No supported objects detected."
    if scene.candidates:
        detail += f" {label} {confidence_summary(scene.candidates, label)}."
    return BehaviorFailure("target_unavailable", f"No match for {label}. {detail}")


class ObjectTarget(BehaviorHandler):
    def refresh(self):
        self.scene = self.ctx.output("detect_objects")
        self.matches = visible_matches(self.scene, self.label)

    def prepare(self, arguments):
        self.label = arguments["object"]
        self.refresh()

    def target(self):
        return self.scene.target(self.matches[0])

    def has_target(self):
        if self.matches:
            return True
        raise missing_target(self.scene, self.label)


TARGET_FAILURES = {
    "stale_detections": "The object scene is too old.",
    "target_unavailable": "No visible object matches the request.",
    "ambiguous_target": "More than one visible object matches.",
}
OBJECT_PRECONDITIONS = (
    Condition(
        "stale_detections",
        lambda h: 0 <= h.ctx.clock() - h.scene.timestamp <= h.configuration["fresh_s"],
        check_at=("validation", "before_execution"),
    ),
    Condition(
        "target_unavailable", ObjectTarget.has_target, check_at=("validation", "before_execution")
    ),
    Condition(
        "ambiguous_target", lambda h: len(h.matches) == 1, check_at=("validation", "before_execution")
    ),
)
TRACKS = ready("detect_objects", "object-tracks.v1")
OBJECT_ARGS = {
    "type": "object",
    "required": ["object"],
    "additionalProperties": False,
    "properties": {"object": {"type": "string", "enum": sorted(TRACKABLE), "examples": ["bottle"]}},
}
