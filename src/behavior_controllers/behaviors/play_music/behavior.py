"""Play an explicit selection with optional motion."""

from behavior_adapter import schemas

from ...schema.behavior import (
    Behavior,
    Execution,
    Interface,
    Presentation,
    seconds,
    settings,
)
from ...schema.dependencies import Dependencies, operation
from ..helpers.playback import playback
from . import audius
from .handler import PlayMusic

SPEC = Behavior(
    name="play_music",
    description="Play a requested recording through the speaker. Pass the search_music run_id as search_id and "
    "the chosen track's id as track_id. Clarify ambiguous matches and never substitute a recording.",
    execution=Execution(handler=PlayMusic),
    interface=Interface(
        failures={
            **audius.PROVIDER_FAILURES,
            "music_decode_failed": "The recording could not be decoded.",
            "result_unavailable": "Search again to get a current list of recordings.",
            "invalid_selection": "The selection does not match a retained search result.",
            "music_stalled": "Audio playback stopped making progress.",
            "playback_stopped": "The speaker stopped before playback finished.",
        },
        arguments={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "sway": {
                    "type": "boolean", "default": True, "x-requires-operation": "sway",
                    "description": "Set false for stillness during playback.",
                },
                "search_id": {"type": "string", "maxLength": 64},
                "track_id": {"type": "string", "pattern": audius.TRACK_ID},
            },
            "required": ["search_id", "track_id"],
        },
    ),
    configuration=settings(stall_s=seconds(15)),
    dependencies=Dependencies(
        results={"search_id": "search_music"},
        operations=(
            operation(
                "stream_audio",
                output=schemas.AUDIO_STREAM,
                access="write",
                metadata=schemas.audio_metadata(drainable=True, max_rate=192000),
            ),
            playback("sway", availability="optional", acquisition="optional"),
        )
    ),
    presentation=Presentation(icon="music", group="Music", form="track_picker"),
)
