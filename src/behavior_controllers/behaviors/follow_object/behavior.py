import logging
from functools import cached_property
from math import hypot

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior
from ...schema.composition import Condition
from ...schema.dependencies import ready
from ...schema.lifecycle import BehaviorFailure
from ...schema.objects import TRACKABLE
from ...schema.triggers import EXPLICIT, on_event
from ..detect_objects.model import confidence_summary
from ..detect_objects.tracks import TRACK_RETENTION_S
from ..helpers.object_target import OBJECT_ARGS, visible_matches
from ..helpers.playback import playback

logger = logging.getLogger(__name__)


class Follow(BehaviorHandler):
    def visible_matches(self, scene):
        return visible_matches(scene, self.label)

    def has_target(self):
        if not self.matches:
            raise BehaviorFailure("target_unavailable", f"No match for {self.label} in the camera view.")
        return True

    def unambiguous(self, matches):
        if len(matches) > 1:
            raise BehaviorFailure(
                "ambiguous_target", f"Multiple matches for {self.label}. Keep only one in view and try again."
            )
        return True

    def prepare(self, arguments):
        self.label = arguments["object"]
        scene = self.ctx.output("detect_objects")
        self.matches = self.visible_matches(scene)
        age = self.ctx.clock() - scene.timestamp
        self.fresh = 0 <= age <= self.configuration["fresh_s"]
        if not self.fresh:
            logger.info("follow_object | %s | stale detections | frame age %.0f ms", self.label, age * 1000)
        else:
            logger.info(
                "follow_object | %s | matches=%d | %s | frame age %.0f ms",
                self.label, len(self.matches), confidence_summary(scene.candidates, self.label), age * 1000,
            )
        if len(self.matches) == 1:
            self.track_id = self.matches[0].id
            return self.track_id

    @cached_property
    def tracking(self):
        # Both invariants and steering must see the same immutable scene.
        scene = self.ctx.output("detect_objects")
        track = next((t for t in scene.tracks if t.id == self.track_id), None)
        return scene, track

    def tracking_unambiguous(self):
        scene, _ = self.tracking
        return self.unambiguous(self.visible_matches(scene))

    def target_retained(self):
        _, track = self.tracking
        return track is not None and self.ctx.clock() - track.seen <= self.configuration["lost_s"]

    def start(self):
        self.lent = False
        self.announce = self.ctx.run.origin.get("trigger_event") == "object_alert"

    def steer(self, point):
        self.close()
        self.operation = self.ctx.start("aim_light_at", point)
        self.point = point

    def lend(self, resources, enabled):
        if enabled:
            self.close()
        self.lent = enabled

    def poll(self):
        scene, track = self.tracking
        del self.tracking  # Refresh on the next tick, including while motion is lent.
        if self.lent:
            return
        if track.seen != scene.timestamp or self.ctx.clock() - track.seen > self.configuration["fresh_s"]:
            self.close()
            return
        point = scene.target(track)
        if self.operation is None:
            self.steer(point)
            if self.announce:
                self.ctx.finished(self.operation)  # Reject an immediately failed aim.
                self.ctx.emit("object_follow_started", {"object": self.label}, observed_at=track.seen)
                self.announce = False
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
    triggers=(EXPLICIT, on_event("object_alert", source="detect_objects")),
    emits={"object_follow_started": OBJECT_ARGS},
    presentation={"icon": "target"},
    description=(
        "Keep the beam aimed at one visible object as it moves, without changing brightness. "
        "Requires a single fresh match. Continues until stopped, the target is lost or the choice becomes ambiguous."
    ),
    preconditions=(
        Condition("stale_detections", lambda h: h.fresh),
        Condition("target_unavailable", Follow.has_target),
        Condition("ambiguous_target", lambda h: h.unambiguous(h.matches)),
    ),
    invariants=(
        Condition("ambiguous_target", Follow.tracking_unambiguous),
        Condition("target_lost", Follow.target_retained),
    ),
    dependencies=(
        ready("detect_objects", "object-tracks.v1"),
        playback("aim_light_at", input="image-point.v1"),
    ),
    arguments={
        "type": "object",
        "required": ["object"],
        "additionalProperties": False,
        "properties": {
            "object": {"type": "string", "enum": sorted(TRACKABLE), "title": "Target object", "examples": ["bottle"]},
        },
    },
    configuration={"fresh_s": 0.5, "lost_s": TRACK_RETENTION_S, "deadband": 0.015},
    concurrency_policy="reuse",
)
