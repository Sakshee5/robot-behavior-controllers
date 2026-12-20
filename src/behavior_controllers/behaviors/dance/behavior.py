"""Shared lifecycle for songs played by the robot SDK."""

from behavior_adapter import schemas

from ...schema.behavior import Lifecycle, Presentation, Timeouts
from ...schema.composition import Call, Condition, when
from ...schema.dependencies import Dependencies, stream
from ..helpers.playback import playback_behavior


def is_neutral(h):
    return h.ctx.latest("body.posture")[1]["is_neutral"]


def dance(name, description):
    return playback_behavior(
        name=name,
        description=description,
        failures={"not_neutral": "Dance setup did not reach the neutral pose."},
        dependencies=Dependencies(streams=(stream("body.posture", schemas.POSTURE),)),
        lifecycle=Lifecycle(
            setup=when(Condition("needs_neutral", lambda h: not is_neutral(h)), Call("neutral")),
            preconditions=(Condition("not_neutral", is_neutral, check_at=("before_execution",)),),
        ),
        timeouts=Timeouts(execution_s=60),
        presentation=Presentation(group="Dances", icon="music"),
    )
