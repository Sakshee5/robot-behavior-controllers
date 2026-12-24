import logging
from functools import cached_property
from math import hypot

from ...runtime.handler import BehaviorHandler
from ...schema.lifecycle import BehaviorFailure
from ..detect_objects.model import confidence_summary
from ..helpers.object_target import missing_target, visible_matches
from ..helpers.visual_aim import VisualAim

logger = logging.getLogger(__name__)


class Follow(BehaviorHandler):
    def visible_matches(self, scene):
        return visible_matches(scene, self.label)

    def has_target(self):
        if not self.matches:
            raise missing_target(self.scene, self.label)
        return True

    def unambiguous(self, matches):
        if len(matches) > 1:
            raise BehaviorFailure(
                "ambiguous_target", f"Multiple matches for {self.label}. Keep only one in view and try again."
            )
        return True

    def prepare(self, arguments):
        self.label = arguments["object"]
        self.scene = scene = self.ctx.output("detect_objects")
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
        self.aim = VisualAim.for_operation(self.ctx)
        self.announce = self.ctx.trigger_event == "object_alert"

    def steer(self, point):
        self.stop_operation()
        self.operation = self.ctx.start("look_at", point)
        self.point = point

    def suspend(self, resources):
        self.stop_operation()

    def resume(self, resources):
        """The next poll steers from a fresh scene once motion is back."""
        if self.aim:
            self.aim.reset(self.ctx.clock())

    def announce_start(self, stamp):
        if self.announce:
            if self.operation is not None:
                self.ctx.finished(self.operation)  # Reject an immediately failed aim.
            self.ctx.emit("object_follow_started", {"object": self.label}, observed_at=stamp)
            self.announce = False

    def poll(self):
        scene, track = self.tracking
        del self.tracking  # Refresh on the next tick, including while motion is lent.
        if self.ctx.lent_resources:
            return
        if track.seen != scene.timestamp or self.ctx.clock() - track.seen > self.configuration["fresh_s"]:
            if self.aim and self.operation is not None:
                self.aim.reset(self.ctx.clock())
            self.stop_operation()
            return
        point = scene.target(track)
        if self.aim:
            if self.aim.ready(self, track.seen, self.configuration["fresh_s"]):
                self.aim.align(self, track.seen, point)
                self.announce_start(track.seen)
        elif self.operation is None:
            self.steer(point)
            self.announce_start(track.seen)
        else:
            self.ctx.finished(self.operation)
            if (
                hypot(point["x"] - self.point["x"], point["y"] - self.point["y"])
                >= self.configuration["deadband"]
            ):
                self.steer(point)
