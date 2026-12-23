"""Play an explicit selection with optional motion."""

from ...schema.behavior import (
    Behavior,
    Communication,
    Execution,
    Interface,
    Lifecycle,
    Presentation,
    Timeouts,
    seconds,
    settings,
)
from ...schema.dependencies import Dependencies
from ..helpers.music import (
    ITEM_ID,
    MUSIC_SESSION,
    TIME_RANGE,
    collection_rules,
    options,
    spotify,
)
from ..helpers.playback import playback, speaker_output
from .handler import PlayMusic

SPEC = Behavior(
    name="play_music",
    description="Play music on the local speaker. For a named selection, "
    "use source=selection with the search_music run_id as search_id and chosen item id as item_id. "
    "Clarify ambiguous matches. For personal collections use the source directly without IDs. "
    "For changes to an existing session, including resuming paused music, use control_music.",
    communication=Communication(allow_service_cancel=False),
    execution=Execution(handler=PlayMusic),
    lifecycle=Lifecycle(suspendable=True),
    timeouts=Timeouts(cleanup_s=8),
    interface=Interface(
        failures={
            **spotify.FAILURES,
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
                "source": {"type": "string", "title": spotify.PLAYER, "enum": ["selection", *spotify.COLLECTIONS]},
                "search_id": {"type": "string", "minLength": 1, "maxLength": 64},
                "item_id": ITEM_ID,
                "time_range": TIME_RANGE,
                "limit": {"type": "integer", "minimum": 1, "maximum": options.MAX_PLAY_LIMIT,
                          "description": "Maximum songs from a personal collection."},
                "shuffle": {"type": "boolean", "default": False},
                "repeat": {"type": "string", "enum": ["off", "context", "track"], "default": "off"},
                "volume": {"type": "integer", "minimum": 0, "maximum": 100,
                           "description": "Initial music volume, only if requested."},
            },
            "required": ["source"],
            "anyOf": [
                {"properties": {"source": {"const": "selection"}, "limit": False, "time_range": False},
                 "required": ["search_id", "item_id"]},
                *collection_rules("source", "search_id", "item_id"),
            ],
        },
    ),
    configuration=settings(stall_s=seconds(15)),
    dependencies=Dependencies(
        services=(MUSIC_SESSION,),
        results={"search_id": "search_music"},
        operations=(
            # Reserve the voice output during music playback without opening a second stream.
            speaker_output(),
            playback("sway", availability="optional", acquisition="optional"),
        )
    ),
    presentation=Presentation(icon="music", group="Music", form="music_picker"),
)
