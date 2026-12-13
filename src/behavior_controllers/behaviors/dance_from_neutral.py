"""Optional example. Enable neutral and dance_gangnam in the same profile."""

from ..schema.behavior import Behavior
from ..schema.composition import Call, Condition, when
from ..schema.dependencies import DependencyCheck


def is_neutral(handler):
    return handler.ctx.latest("lamp.state")[1]["is_neutral"]


NEUTRAL = Condition("not_neutral", is_neutral)
RESET = when(Condition("needs_neutral", lambda h: not is_neutral(h)), Call("neutral"))

SPEC = Behavior(
    name="dance_from_neutral",
    description="Start and finish the dance in neutral, including after a stop.",
    execution="finite",
    dependencies=(DependencyCheck("streams", "lamp.state", "lamp-state.v1", access="read"),),
    setup=RESET,
    preconditions=(NEUTRAL,),
    body=Call("dance_gangnam"),
    cleanup=RESET,
    postconditions=(NEUTRAL,),
    recovery=Call("neutral"),
    timeout_s=60,
)
