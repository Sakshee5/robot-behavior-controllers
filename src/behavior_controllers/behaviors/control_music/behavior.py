"""Route a single command to the current playback session."""

from ...schema.behavior import (
    Behavior,
    Communication,
    Concurrency,
    Execution,
    Interface,
    Lifecycle,
    Presentation,
    Timeouts,
)
from ...schema.composition import Condition
from ...schema.dependencies import Dependencies
from ..helpers.music import MUSIC_SESSION, spotify
from .handler import ControlMusic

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
    communication=Communication(allow_service_cancel=False),
    execution=Execution(handler=ControlMusic),
    dependencies=Dependencies(services=(MUSIC_SESSION,)),
    lifecycle=Lifecycle(preconditions=(
        Condition("music_not_playing", ControlMusic.has_active_session,
                  check_at=("validation", "before_execution")),
    )),
    concurrency=Concurrency(policy="queue"),
    timeouts=Timeouts(execution_s=8),
    interface=Interface(
        failures={
            **spotify.CONTROL_FAILURES,
            "resume_requires_request": "Only a user request can resume playback.",
        },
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
