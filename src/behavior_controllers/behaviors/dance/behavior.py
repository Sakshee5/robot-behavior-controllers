"""Shared lifecycle for songs played by the lamp SDK."""

from ...runtime.sdk_capability_handler import SDKCapabilityHandler
from ...schema.behavior import Behavior
from ...schema.composition import Call, Condition, when
from ...schema.dependencies import DependencyCheck


def is_neutral(handler):
    return handler.ctx.latest("lamp.state")[1]["is_neutral"]


def dance(name, description):
    return Behavior(
        name=name,
        description=description,
        presentation={"group": "Dances", "icon": "music"},
        execution="finite",
        dependencies=(
            DependencyCheck("streams", "lamp.state", "lamp-state.v1", access="read"),
            DependencyCheck("operations", name, "playback.v1", "empty.v1", "write"),
        ),
        setup=when(Condition("needs_neutral", lambda h: not is_neutral(h)), Call("neutral")),
        preconditions=(Condition("not_neutral", is_neutral),),
        handler=SDKCapabilityHandler,
        timeout_s=60,
    )
