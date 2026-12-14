"""Locate or briefly indicate a single currently visible object."""
from ...runtime.handler import BehaviorHandler
from ...runtime.lifecycle import check
from ...schema.behavior import Behavior
from ...schema.composition import Call, Condition, when
from ...schema.dependencies import ready
from ..detect_objects.model import TRACKABLE
from ..playback import playback


def visible_matches(scene, label):
    return [t for t in scene.tracks if t.seen == scene.timestamp and t.box.label == label]


class ObjectTarget(BehaviorHandler):
    def refresh(self):
        self.scene = self.ctx.output("detect_objects")
        self.matches = visible_matches(self.scene, self.label)

    def prepare(self, arguments):
        self.label = arguments["object"]
        self.duration = arguments.get("duration_s")
        self.moved = False
        self.refresh()

    def target(self):
        return self.scene.target(self.matches[0])


class Locate(ObjectTarget):
    def poll(self):
        return self.target()


class Point(ObjectTarget):
    def start(self):
        self.refresh()
        check(CHECKS, self)
        self.operation = self.ctx.start("aim_light_at", self.target())
        self.moved = True
        self.until = None

    def poll(self):
        if self.until is None and self.ctx.finished(self.operation):
            self.until = self.ctx.clock() + self.duration
        if self.until is not None and self.ctx.clock() >= self.until:
            return {}


CHECKS = (
    Condition("stale_detections", lambda h: 0 <= h.ctx.clock() - h.scene.timestamp <= 0.5),
    Condition("target_unavailable", lambda h: bool(h.matches)),
    Condition("ambiguous_target", lambda h: len(h.matches) == 1),
)
TRACKS = ready("detect_objects", "object-tracks.v1")
OBJECT = {"type": "string", "enum": sorted(TRACKABLE), "examples": ["bottle"]}
ARGS = {"type": "object", "required": ["object"], "additionalProperties": False, "properties": {"object": OBJECT}}
SPECS = (
    Behavior("locate_object", "immediate", Locate, arguments=ARGS, dependencies=(TRACKS,), preconditions=CHECKS,
             description="Find a single visible object and return its normalized center.",
             result_schema={"type": "object", "required": ["x", "y", "aspect"]}),
    Behavior("point_at_object", handler=Point, description="Point briefly at one visible object, then return to neutral.",
             arguments=dict(ARGS, properties={"object": OBJECT, "duration_s": {
                 "type": "number", "minimum": 0.1, "maximum": 30, "default": 3}}),
             dependencies=(TRACKS, playback("aim_light_at", input="image-point.v1")), preconditions=CHECKS,
             cleanup=when(Condition("moved", lambda h: h.moved), Call("neutral"))),
)
