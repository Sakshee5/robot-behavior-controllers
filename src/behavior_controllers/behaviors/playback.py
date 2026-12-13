"""Shared declarations for the lamp adapter's playback operations."""

from ..runtime.sdk_capability_handler import SDKCapabilityHandler
from ..schema.behavior import Behavior
from ..schema.dependencies import operation


def playback(name, *, input="empty.v1"):
    return operation(name, input=input, output="playback.v1", access="write")


def playback_behavior(name, *, dependencies=(), **options):
    """Expose a same-named SDK playback with optional extra dependencies."""
    return Behavior(
        name=name, handler=SDKCapabilityHandler,
        dependencies=(*dependencies, playback(name)), **options,
    )
