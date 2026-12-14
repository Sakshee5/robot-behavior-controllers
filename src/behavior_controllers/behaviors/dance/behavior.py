"""Shared lifecycle for songs played by the lamp SDK."""

from ...schema.composition import Call, Condition, when
from ...schema.dependencies import stream
from ..helpers.playback import playback_behavior


def is_neutral(h):
    return h.ctx.latest("lamp.state")[1]["is_neutral"]


def dance(name, description):
    return playback_behavior(
        name=name,
        description=description,
        presentation={"group": "Dances", "icon": "music"},
        dependencies=(stream("lamp.state", "lamp-state.v1"),),
        setup=when(Condition("needs_neutral", lambda h: not is_neutral(h)), Call("neutral")),
        preconditions=(Condition("not_neutral", is_neutral, after_setup=True),),
        timeout_s=60,
    )
