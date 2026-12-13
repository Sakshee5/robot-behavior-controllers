import logging
from math import hypot

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.dependencies import DependencyCheck
from ...schema.lifecycle import BehaviorFailure
from ...schema.resources import ResourcePolicy
from ..detect_objects.model import TRACKABLE, confidence_summary
from ..detect_objects.tracks import TRACK_RETENTION_S

logger = logging.getLogger(__name__)


class Follow(BehaviorHandler):
    def visible_target(self, scene, *, request_age=None):
        matches = [t for t in scene.tracks if t.seen == scene.timestamp and t.box.label == self.label]
        if request_age is not None:
            logger.info(
                "follow_object | %s | matches=%d | %s | frame age %.0f ms",
                self.label, len(matches), confidence_summary(scene.candidates, self.label), request_age * 1000,
            )
        if len(matches) > 1:
            raise BehaviorFailure(
                "ambiguous_target", f"Multiple matches for {self.label}. Keep only one in view and try again."
            )
        return matches[0] if matches else None

    def prepare(self, arguments):
        self.label = arguments["object"]
        scene = self.ctx.output("detect_objects")
        age = self.ctx.clock() - scene.timestamp
        if not 0 <= age <= self.configuration["fresh_s"]:
            logger.info("follow_object | %s | stale detections | frame age %.0f ms", self.label, age * 1000)
            raise BehaviorFailure("stale_detections")
        track = self.visible_target(scene, request_age=age)
        if track is None:
            raise BehaviorFailure("target_unavailable", f"No match for {self.label} in the camera view.")
        self.point = scene.target(track)
        self.track_id = track.id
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
        track = self.visible_target(scene)
        # Only the original track can resume after a brief occlusion.
        if track is None or track.id != self.track_id:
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
    presentation={"icon": "target"},
    description="Keep the light on a moving object. Only one object of the selected type can be in view.",
    dependencies=(
        DependencyCheck("ready", "detect_objects", "object-tracks.v1"),
        DependencyCheck("operations", "aim_light_at", "playback.v1", "image-point.v1", "write"),
    ),
    arguments={
        "type": "object",
        "required": ["object"],
        "additionalProperties": False,
        "properties": {
            "object": {"type": "string", "enum": sorted(TRACKABLE), "title": "Target object", "examples": ["bottle"]},
        },
    },
    emits={"hold": {"type": "object"}, "resume": {"type": "object"}},
    configuration={"fresh_s": 0.5, "lost_s": TRACK_RETENTION_S, "deadband": 0.015},
    resources=ResourcePolicy(lends_to=("acknowledge",)),
    concurrency_policy="reuse",
)
