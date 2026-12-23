"""Route a single command to the current playback session."""

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import (
    Behavior,
    Concurrency,
    Execution,
    Interface,
    Lifecycle,
    Presentation,
    Timeouts,
)
from ...schema.composition import Condition
from ..helpers.music import provider


class ControlMusic(BehaviorHandler):
    def prepare(self, arguments):
        self.options = arguments
        # A queued command must never move to a replacement session.
        self.song = self.ctx.runtime.by_name("play_music")

    def has_active_session(self):
        return (self.song is not None and self.song.live and not self.song.paused
                and self.song.handler.status in ("playing", "user_paused"))

    def start(self):
        self.pending = self.song.handler.control(self.options)

    def poll(self):
        if self.pending.done():
            return self.pending.result()


LEVEL = {"type": "integer", "minimum": 0, "maximum": 100}
POSITION = {"type": "integer", "minimum": 0, "title": "Position (seconds)"}
TRANSPORT = ["pause", "resume", "next", "previous", "restart"]
ACTION = {"type": "string", "enum": ["volume", *TRANSPORT, "seek"]}

SPEC = Behavior(
    name="control_music",
    description="Control the current play_music session. Use next to skip, previous to go back, "
    "restart to replay the current track, or seek with position_s in seconds. "
    "Pause keeps the session and frees the speaker for conversation. Resume continues the song. "
    "To stop it use cancel_run. "
    "For volume use an exact level or a signed delta (default to +10 for louder, -10 for quieter). "
    "Wait for completion.",
    execution=Execution(handler=ControlMusic),
    lifecycle=Lifecycle(preconditions=(
        Condition("music_not_playing", ControlMusic.has_active_session,
                  check_at=("validation", "before_execution")),
    )),
    concurrency=Concurrency(policy="queue"),
    timeouts=Timeouts(execution_s=8),
    interface=Interface(
        failures=provider.CONTROL_FAILURES,
        arguments={
            "type": "object", "additionalProperties": False, "required": ["action"], "maxProperties": 2,
            "properties": {
                "action": ACTION,
                "volume": {**LEVEL, "title": "Volume (%)", "description": "Set a level from 0 to 100."},
                "delta": {"type": "integer", "minimum": -100, "maximum": 100, "title": "Change (points)",
                          "description": "Use positive values for louder and negative values for quieter."},
                "position_s": POSITION,
            },
            "anyOf": [
                {"properties": {"action": {"enum": TRANSPORT}}, "maxProperties": 1},
                {"properties": {"action": {"const": "seek"}}, "required": ["position_s"]},
                {"properties": {"action": {"const": "volume"}}, "required": ["volume"]},
                {"properties": {"action": {"const": "volume"}}, "required": ["delta"]},
            ],
        },
        result={"type": "object", "additionalProperties": False, "required": ["action"],
                "properties": {"action": ACTION, "volume": LEVEL, "position_s": POSITION}},
    ),
    presentation=Presentation(icon="music", group="Music", form="music_controls"),
)
