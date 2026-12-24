"""Turn a sustained sighting into one request per ball encounter."""

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import (
    Activation, Communication, Lifecycle, Presentation, Timeouts, launch_service, seconds, settings,
)
from ...schema.composition import Condition
from ...schema.dependencies import Dependencies, ready, stream
from ...schema.triggers import EXPLICIT, on_event
from ..helpers.encounter import Encounter
from ..helpers.playback import playback_behavior

FRESH_S = 0.5


class DetectBall(BehaviorHandler):
    def start(self):
        self.encounter = Encounter(self.configuration["dwell_s"], self.configuration["absence_s"])
        self.output = (float("-inf"), False)

    def poll(self):
        ctx = self.ctx
        stamp, ball = ctx.latest("camera.ball")
        seen = ball["seen"] is True
        self.output = (stamp, seen)
        if not 0 <= ctx.clock() - stamp <= FRESH_S:
            return
        _, state = ctx.latest("duck.state")
        available = (ctx.can_trigger_actions and state["policy"] == "walk"
                     and not any(state.get("safety", {}).get(flag) for flag in ("fallen", "limp", "picked_up"))
                     and not state.get("soccer") and not ctx.foreground_busy_for("play_soccer"))
        if self.encounter.observe(stamp, seen, seen, allow_alert=available):
            ctx.emit("ball_detected", observed_at=stamp)

    def ready(self):
        return 0 <= self.ctx.clock() - self.output[0] <= FRESH_S


def visible(handler):
    stamp, seen = handler.ctx.output("detect_ball")
    return seen and 0 <= handler.ctx.clock() - stamp <= FRESH_S


SPECS = (
    launch_service(
        name="detect_ball", handler=DetectBall,
        description="Watch the head camera for sustained sightings of the purple soccer ball.",
        dependencies=Dependencies(streams=(stream("camera.ball", "ball-sighting.v1"),
                                           stream("duck.state", "microduck-state.v1"))),
        configuration=settings(dwell_s=seconds(0.35), absence_s=seconds(3.0)),
        communication=Communication(provides="ball-visibility.v1", emits={"ball_detected": {
            "type": "object", "additionalProperties": False,
        }}),
        timeouts=Timeouts(ready_s=5),
    ),
    playback_behavior(
        "play_soccer",
        description="Approach the visible purple ball and attempt one kick. Contact is unconfirmed.",
        activation=Activation(triggers=(EXPLICIT, on_event("ball_detected", source="detect_ball"))),
        dependencies=Dependencies(services=(ready("detect_ball", "ball-visibility.v1"),)),
        lifecycle=Lifecycle(preconditions=(Condition("ball_unavailable", visible,
                                                    check_at=("validation", "before_execution")),)),
        failures={"ball_unavailable": "Wait for a fresh sighting of the purple ball."},
        presentation=Presentation(group="Motion", icon="target"),
        timeouts=Timeouts(execution_s=25, cleanup_s=4),
    ),
)
