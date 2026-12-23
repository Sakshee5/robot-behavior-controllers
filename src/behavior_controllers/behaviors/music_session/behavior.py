"""Share a local Spotify receiver and the active session's controls."""

from ...schema.behavior import Communication, Timeouts, launch_service
from ..helpers.music import MUSIC_SESSION
from .handler import MusicSession

SPEC = launch_service(
    name=MUSIC_SESSION.name,
    description="Manage the local Spotify receiver and publish controls for the current playback session.",
    handler=MusicSession,
    continue_during_rest=True,
    communication=Communication(provides=MUSIC_SESSION.output),
    timeouts=Timeouts(ready_s=15),
)
