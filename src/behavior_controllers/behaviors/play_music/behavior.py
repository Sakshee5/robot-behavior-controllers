"""Play an explicit selection with optional motion."""

from ...schema.behavior import (
    Behavior,
    Execution,
    Interface,
    Presentation,
    seconds,
    settings,
)
from ...schema.dependencies import Dependencies
from ..helpers.music import COLLECTIONS, ITEM_ID, TIME_RANGE, provider
from ..helpers.playback import playback, speaker_output
from .handler import PlayMusic

SPEC = Behavior(
    name="play_music",
    description="Play music on the local Soloist speaker. For a named track, album, artist or playlist, "
    "use source=selection with the search_music run_id as search_id and chosen item id as item_id. "
    "Clarify ambiguous matches. For liked, top_tracks or recently_played use that source directly without IDs.",
    execution=Execution(handler=PlayMusic),
    interface=Interface(
        failures={
            **provider.FAILURES,
            "result_unavailable": "Search again to get a current list of recordings.",
            "invalid_selection": "The selection does not match a retained search result.",
            "music_stalled": "Audio playback stopped making progress.",
        },
        arguments={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "sway": {
                    "type": "boolean", "default": True, "x-requires-operation": "sway",
                    "description": "Set false for stillness during playback.",
                },
                "source": {"type": "string", "enum": ["selection", *COLLECTIONS]},
                "search_id": {"type": "string", "minLength": 1, "maxLength": 64},
                "item_id": ITEM_ID,
                "time_range": TIME_RANGE,
                "limit": {"type": "integer", "minimum": 1, "maximum": 50,
                          "description": "Personal collections only. Up to 20 songs by default."},
                "shuffle": {"type": "boolean", "default": False},
                "repeat": {"type": "string", "enum": ["off", "context", "track"], "default": "off"},
                "volume": {"type": "integer", "minimum": 0, "maximum": 100,
                           "description": "Change speaker volume only if requested."},
            },
            "required": ["source"],
            "anyOf": [
                {"properties": {"source": {"const": "selection"}, "limit": False, "time_range": False},
                 "required": ["search_id", "item_id"]},
                {"properties": {"source": {"const": "top_tracks"}, "search_id": False, "item_id": False}},
                {"properties": {"source": {"enum": ["liked", "recently_played"]}, "search_id": False,
                                "item_id": False, "time_range": False}},
            ],
        },
    ),
    configuration=settings(stall_s=seconds(15)),
    dependencies=Dependencies(
        results={"search_id": "search_music"},
        operations=(
            # Reserve the voice output during Spotify playback without opening a second stream.
            speaker_output(),
            playback("sway", availability="optional", acquisition="optional"),
        )
    ),
    presentation=Presentation(icon="music", group="Music", form="music_picker"),
)
