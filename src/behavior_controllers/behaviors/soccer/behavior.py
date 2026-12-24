"""Coordinate ball play and local exploration."""

from dataclasses import dataclass

from behavior_adapter import schemas

from ...runtime.handler import BehaviorHandler
from ...runtime.sdk_capability_handler import SDKCapabilityHandler
from ...schema.behavior import (
    Activation, Behavior, Communication, Execution, Interface, Lifecycle, Presentation, Timeouts,
    launch_service, seconds, settings,
)
from ...schema.composition import Call, Condition
from ...schema.dependencies import Dependencies, ready, stream
from ...schema.lifecycle import BehaviorFailure
from ...schema.triggers import CHILD, EXPLICIT
from ..helpers.encounter import Encounter
from ..helpers.playback import playback

FRESH_S = 0.5
STATE = stream("duck.state", "microduck-state.v1")
DEPTH = stream("duck.depth", "tof-grid.v1")


def can_move(ctx):
    try:
        _, state = ctx.latest("duck.state")
    except (OSError, RuntimeError, ValueError):
        return False
    return (state.get("policy") == "walk" and not state.get("soccer")
            and not any(state.get("safety", {}).get(flag) for flag in ("fallen", "limp", "picked_up")))


@dataclass(frozen=True)
class Visibility:
    stamp: float = float("-inf")
    seen: bool = False
    latched: bool = False

    def fresh(self, now):
        return 0 <= now - self.stamp <= FRESH_S


class DetectBall(BehaviorHandler):
    def start(self):
        self.encounter = Encounter(self.configuration["dwell_s"], self.configuration["absence_s"])
        self.output = Visibility()

    def poll(self):
        ctx = self.ctx
        playing = any(ctx.active_arguments(name) is not None for name in
                      ("play_soccer", "find_and_play_soccer", "find_ball"))
        if playing:
            # This includes manual games and the time spent lending to a gesture.
            self.encounter.latched = True
            self.encounter.absent_since = self.encounter.qualifying_since = None
        try:
            stamp, ball = ctx.latest("camera.ball")
        except (OSError, RuntimeError, ValueError):
            self.output = Visibility()
            return
        seen = ball["seen"] is True
        if not playing and 0 <= ctx.clock() - stamp <= FRESH_S:
            available = (seen and ctx.can_trigger_actions and can_move(ctx)
                         and not ctx.foreground_busy_for("play_soccer"))
            if self.encounter.observe(stamp, seen, seen, allow_alert=available):
                ctx.emit("ball_detected", observed_at=stamp)
        self.output = Visibility(stamp, seen, self.encounter.latched)

    def ready(self):
        return self.output.fresh(self.ctx.clock())


def visible(handler):
    ball = handler.ctx.output("detect_ball")
    return ball.seen and ball.fresh(handler.ctx.clock())


def search_allowed(handler):
    # A spontaneous search must not give a declined encounter a second draw.
    if handler.ctx.authority != "background":
        return True
    ball = handler.ctx.output("detect_ball")
    return ball.fresh(handler.ctx.clock()) and not (ball.seen or ball.latched)


class FindBall(BehaviorHandler):
    """Use the existing depth-guided Wander operation only while searching."""

    def start(self):
        self.since = None

    def poll(self):
        ball = self.ctx.output("detect_ball")
        if ball.seen and ball.fresh(self.ctx.clock()):
            self.stop_operation()
            if self.since is None:
                self.since = ball.stamp
            if ball.stamp - self.since >= self.configuration["dwell_s"]:
                return {"found": True}
            return
        self.since = None
        if self.operation is None:
            if not can_move(self.ctx):
                raise BehaviorFailure("unavailable", "Stand before searching for a ball.")
            self.operation = self.ctx.start("wander", {})
        if self.ctx.finished(self.operation):
            raise BehaviorFailure("search_ended", "Exploration ended without a sighting.")


class PlaySoccer(SDKCapabilityHandler):
    def start(self):
        self.operation = self.ctx.start("play_soccer", {})

    def suspend(self, resources):
        if not self.ready_to_close():
            return False
        self.stop_operation()

    def resume(self, resources):
        # The transfer must finish before another adapter operation can start.
        pass

    def poll(self):
        if self.ctx.lent_resources:
            return
        if self.operation is None:
            self.start()
        return super().poll()


class Wander(BehaviorHandler):
    def poll(self):
        error = self.ctx.optional_error("wander")
        if error:
            raise BehaviorFailure("wander_failed", error)
        if can_move(self.ctx):
            self.ctx.try_start("wander", {})
        else:
            self.ctx.stop_optional("wander")


SPECS = (
    launch_service(
        name="detect_ball", handler=DetectBall,
        description="Watch the head camera for sustained sightings of the purple soccer ball.",
        dependencies=Dependencies(streams=(stream("camera.ball", "ball-sighting.v1"), STATE)),
        configuration=settings(dwell_s=seconds(0.35), absence_s=seconds(3.0)),
        communication=Communication(provides="ball-visibility.v1", emits={"ball_detected": {
            "type": "object", "additionalProperties": False,
            "description": "The head camera has a sustained sighting of the purple ball.",
        }}),
        timeouts=Timeouts(ready_s=5),
    ),
    Behavior(
        name="play_soccer",
        description="Play only with a currently visible purple ball. Track, kick and reacquire until stopped. "
                    "If no ball is visible, use a search behavior if available. Contact is unconfirmed.",
        communication=Communication(activity_notice="Playing soccer with a visible purple ball. "
                                    "Kick attempts cannot confirm contact.", speech="optional"),
        execution=Execution(type="ongoing", handler=PlaySoccer),
        dependencies=Dependencies(services=(ready("detect_ball", "ball-visibility.v1"),),
                                  operations=(playback("play_soccer"),)),
        lifecycle=Lifecycle(preconditions=(Condition("ball_unavailable", visible,
                                                    check_at=("validation", "before_execution")),)),
        interface=Interface(result=schemas.playback_result("play_soccer"),
                            failures={"ball_unavailable": "Wait for a fresh sighting of the purple ball."}),
        presentation=Presentation(group="Motion", icon="target"),
        timeouts=Timeouts(cleanup_s=4),
    ),
    Behavior(
        name="find_ball",
        description="Look for the purple ball for up to 25 seconds. This may walk and turn. "
                    "Success confirms a fresh sighting. Use only for a search without playing.",
        communication=Communication(activity_notice="Searching nearby for a purple ball. A timeout only means "
                                    "no confirmed sighting during this search."),
        execution=Execution(handler=FindBall),
        activation=Activation(triggers=(EXPLICIT, CHILD)),
        dependencies=Dependencies(services=(ready("detect_ball", "ball-visibility.v1"),),
                                  operations=(playback("wander"),), streams=(STATE, DEPTH)),
        configuration=settings(dwell_s=seconds(0.35)),
        interface=Interface(result={"type": "object", "required": ["found"],
                                    "properties": {"found": {"const": True}}}),
        timeouts=Timeouts(execution_s=25, cleanup_s=4),
        presentation=Presentation(group="Motion", icon="search"),
    ),
    Behavior(
        name="find_and_play_soccer",
        description="Use for requests to find a ball and play, or to play when visibility is unknown. "
                    "May explore for up to 25 seconds. Start soccer only after a sighting. "
                    "Ongoing until stopped. Cancel the root to stop searching or playing.",
        communication=Communication(activity_notice="Found the purple ball and started playing soccer. "
                                    "Kick contact is unconfirmed.", speech="optional"),
        execution=Execution(type="ongoing", handler=PlaySoccer),
        dependencies=Dependencies(services=(ready("detect_ball", "ball-visibility.v1"),),
                                  operations=(playback("play_soccer"),)),
        lifecycle=Lifecycle(setup=Call("find_ball"), preconditions=(
            Condition("search_unavailable", search_allowed, check_at=("validation",)),
            Condition("ball_unavailable", visible, check_at=("before_execution",)),)),
        timeouts=Timeouts(cleanup_s=6),
        presentation=Presentation(group="Motion", icon="target"),
    ),
    Behavior(
        name="wander",
        communication=Communication(activity_notice="Exploring locally, without a specific destination."),
        description="Use for “wander”, “roam” or “explore”. Start standing. Ongoing, return immediately. Walk and turn using depth until cancelled or blocked for 20 seconds. No search result. Use a bounded search for a specific object.",
        execution=Execution(type="ongoing", handler=Wander),
        dependencies=Dependencies(streams=(STATE, DEPTH), operations=(playback("wander", acquisition="optional"),)),
        interface=Interface(failures={"wander_failed": "Wander stopped. Check depth and robot state."}),
        presentation=Presentation(group="Motion", icon="search"),
    ),
)
