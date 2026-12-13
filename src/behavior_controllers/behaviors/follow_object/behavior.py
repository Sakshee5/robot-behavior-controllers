from math import hypot

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.dependencies import DependencyCheck
from ...schema.lifecycle import BehaviorFailure
from ...schema.resources import ResourcePolicy
from ..detect_objects.tracks import TRACK_RETENTION_S


class Follow(BehaviorHandler):
    def prepare(self, arguments):
        label = arguments.get("object")
        side = arguments.get("side")
        track_id = arguments.get("track_id")
        scene = self.ctx.output("detect_objects")
        if not 0 <= self.ctx.clock() - scene.timestamp <= self.configuration["fresh_s"]:
            raise BehaviorFailure("stale_detections")
        matches = [
            t
            for t in scene.tracks
            if t.seen == scene.timestamp and t.box.label == label and (track_id is None or t.id == track_id)
        ]
        if not matches:
            raise BehaviorFailure("target_unavailable")
        if len(matches) > 1:
            matches.sort(key=lambda t: t.box.x, reverse=side == "right")
            if not side or abs(matches[0].box.x - matches[1].box.x) <= self.configuration["ambiguity_dx"]:
                raise BehaviorFailure("ambiguous_target")
        self.point = scene.target(matches[0])
        self.track_id = matches[0].id
        return self.track_id

    def start(self):
        self.lent = False
        self.steer(self.point)

    def steer(self, point):
        self.close()
        self.operation = self.ctx.start("aim_light_at", point)
        self.point = point

    def lend(self, resources, enabled):
        if enabled:
            self.close()
        self.lent = enabled

    def poll(self):
        scene = self.ctx.output("detect_objects")
        track = next((t for t in scene.tracks if t.id == self.track_id), None)
        now = self.ctx.clock()
        if not track or now - track.seen > self.configuration["lost_s"]:
            raise BehaviorFailure("target_lost")
        if self.lent:
            return
        if track.seen != scene.timestamp or now - track.seen > self.configuration["fresh_s"]:
            if self.operation is not None:
                self.close()
                self.ctx.emit("hold")
            return
        point = scene.target(track)
        if self.operation is None:
            self.ctx.emit("resume")
            self.steer(point)
        else:
            self.ctx.finished(self.operation)
            if (
                hypot(point["x"] - self.point["x"], point["y"] - self.point["y"])
                >= self.configuration["deadband"]
            ):
                self.steer(point)


SPEC = Behavior(
    "follow_object",
    "ongoing",
    Follow,
    dependencies=(
        DependencyCheck("ready", "detect_objects", "object-tracks.v1"),
        DependencyCheck("operations", "aim_light_at", "playback.v1", "image-point.v1", "write"),
    ),
    arguments={
        "type": "object",
        "required": ["object"],
        "additionalProperties": False,
        "properties": {
            "object": {"type": "string", "pattern": r"\S"},
            "side": {"type": "string", "enum": ["left", "right"]},
            "track_id": {"type": "integer", "minimum": 1},
        },
        "not": {"required": ["side", "track_id"]},
    },
    emits={"hold": {"type": "object"}, "resume": {"type": "object"}},
    configuration={"fresh_s": 0.5, "lost_s": TRACK_RETENTION_S, "deadband": 0.015, "ambiguity_dx": 0.02},
    resources=ResourcePolicy(lends_to=("acknowledge",)),
    concurrency_policy="reuse",
)
