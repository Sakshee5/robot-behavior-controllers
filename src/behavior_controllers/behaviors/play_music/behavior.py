"""Play an explicit selection with optional motion."""

from ...schema.behavior import Behavior
from ...schema.dependencies import operation
from ..helpers.playback import playback
from . import audius
from .handler import PlayMusic

RATE = {"type": "integer", "minimum": 1, "maximum": 192000}

SPEC = Behavior(
    "play_music", handler=PlayMusic,
    description=(
        "Play a requested recording through the speaker. Pass the search_music run_id as search_id and "
        "the chosen track's id as track_id. Clarify ambiguous matches and never substitute a recording. "
        "Set sway=false for stillness. Use demo=true only for a requested local demo."
    ),
    dependencies=(
        operation("play_audio", input="mono-f32.v1", output="empty.v1", access="write",
                  metadata={"required": ["sample_rate"], "properties": {"sample_rate": RATE}}),
        operation("stream_audio", output="audio-stream.v1", access="write", metadata={
            "required": ["sample_rate", "drainable"],
            "properties": {"sample_rate": RATE, "drainable": {"const": True}},
        }),
        playback("sway", availability="optional", acquisition="optional"),
    ),
    arguments={
        "type": "object", "additionalProperties": False,
        "properties": {
            "sway": {"type": "boolean", "default": True},
            "demo": {"const": True},
            "search_id": {"type": "string", "maxLength": 64},
            "track_id": {"type": "string", "pattern": audius.TRACK_ID},
        },
        "oneOf": [
            {"required": ["demo"], "not": {"anyOf": [{"required": ["search_id"]}, {"required": ["track_id"]}]}},
            {"required": ["search_id", "track_id"], "not": {"required": ["demo"]}},
        ],
    },
    presentation={"icon": "music", "group": "Music"},
)
