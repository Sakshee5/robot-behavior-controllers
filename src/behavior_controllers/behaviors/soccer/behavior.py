"""Coordinate automatic ball play and request-only local exploration."""

from behavior_adapter import schemas

from ...runtime.handler import BehaviorHandler
from ...runtime.sdk_capability_handler import SDKCapabilityHandler
from ...schema.behavior import (
    Activation, Behavior, Communication, Execution, Interface, Lifecycle, Presentation, Timeouts,
    launch_service, seconds, settings,
)
from ...schema.composition import Condition
from ...schema.dependencies import Dependencies, ready, stream
from ...schema.lifecycle import BehaviorFailure
from ...schema.triggers import EXPLICIT, on_event
from ..helpers.encounter import Encounter
from ..helpers.playback import playback

FRESH_S = 0.5
STATE = stream("duck.state", "microduck-state.v1")


def can_move(ctx):
    try:
        _, state = ctx.latest("duck.state")
    except (OSError, RuntimeError, ValueError):
        return False
    return (state.get("policy") == "walk" and not state.get("soccer")
            and not any(state.get("safety", {}).get(flag) for flag in ("fallen", "limp", "picked_up")))


class DetectBall(BehaviorHandler):
    def start(self):
        self.encounter = Encounter(self.configuration["dwell_s"], self.configuration["absence_s"])
        self.output = (float("-inf"), False)

    def poll(self):
        ctx = self.ctx
        playing = ctx.active_arguments("play_soccer") is not None
        if playing:
            # This includes manual games and the time spent lending to a gesture.
            self.encounter.latched = True
            self.encounter.absent_since = self.encounter.qualifying_since = None
        try:
            stamp, ball = ctx.latest("camera.ball")
        except (OSError, RuntimeError, ValueError):
            self.output = (float("-inf"), False)
            return
        seen = ball["seen"] is True
        self.output = (stamp, seen)
        if playing or not 0 <= ctx.clock() - stamp <= FRESH_S:
            return
        available = (seen and ctx.can_trigger_actions and can_move(ctx)
                     and not ctx.foreground_busy_for("play_soccer"))
        if self.encounter.observe(stamp, seen, seen, allow_alert=available):
            ctx.emit("ball_detected", observed_at=stamp)

    def ready(self):
        return 0 <= self.ctx.clock() - self.output[0] <= FRESH_S


def visible(handler):
    stamp, seen = handler.ctx.output("detect_ball")
    return seen and 0 <= handler.ctx.clock() - stamp <= FRESH_S


class PlaySoccer(SDKCapabilityHandler):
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
        }}),
        timeouts=Timeouts(ready_s=5),
    ),
    Behavior(
        name="play_soccer",
        description="Chase, kick and search for the purple ball until cancelled. Contact is unconfirmed.",
        execution=Execution(type="ongoing", handler=PlaySoccer),
        activation=Activation(triggers=(EXPLICIT, on_event("ball_detected", source="detect_ball"))),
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
        name="wander",
        description="Explore locally until cancelled. Pause for soccer and gestures, then resume when standing.",
        execution=Execution(type="ongoing", handler=Wander),
        dependencies=Dependencies(streams=(STATE,), operations=(playback("wander", acquisition="optional"),)),
        interface=Interface(failures={"wander_failed": "Wander stopped. Check depth and robot state."}),
        presentation=Presentation(group="Motion", icon="search"),
    ),
)
