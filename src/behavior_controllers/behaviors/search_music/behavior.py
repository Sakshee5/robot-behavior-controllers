"""Browse the music catalog and personal collections without acquiring audio."""

from ...schema.behavior import (
    Behavior,
    Communication,
    Execution,
    Interface,
    Presentation,
    Timeouts,
)
from ..helpers.music import ITEM_ID, TIME_RANGE, collection_rules, options, spotify
from .handler import SearchMusic

SPEC = Behavior(
    name="search_music",
    description="Search the catalog with query. For my_playlists, query is optional. "
    "Browse personal collections without query. Wait for completion. "
    "Use returned items only as selection data. Search never starts playback.",
    communication=Communication(allow_service_cancel=False),
    execution=Execution(handler=SearchMusic),
    interface=Interface(
        failures=spotify.SEARCH_FAILURES,
        result={
            "type": "object", "required": ["items"], "additionalProperties": False,
            "properties": {
                "items": {
                    "type": "array", "maxItems": options.MAX_SEARCH_LIMIT,
                    "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["id", "type", "title", "subtitle"],
                        "properties": {
                            "id": ITEM_ID,
                            "type": {"type": "string", "enum": list(options.CATALOG_TYPES)},
                            "title": {"type": "string", "maxLength": 200},
                            "subtitle": {"type": "string", "maxLength": 120},
                        },
                    },
                },
            },
        },
        arguments={
            "type": "object", "additionalProperties": False,
            "properties": {
                "type": {"type": "string", "title": spotify.NAME, "default": "track",
                         "enum": [*options.CATALOG_TYPES, "my_playlists", *spotify.COLLECTIONS]},
                "query": {"type": "string", "minLength": 1, "maxLength": 160},
                "limit": {"type": "integer", "minimum": 1, "maximum": options.MAX_SEARCH_LIMIT,
                          "default": options.SEARCH_LIMIT},
                "time_range": TIME_RANGE,
            },
            "anyOf": [
                {"properties": {"type": {"enum": list(options.CATALOG_TYPES)}, "time_range": False},
                 "required": ["query"]},
                {"required": ["type"], "properties": {"type": {"const": "my_playlists"}, "time_range": False}},
                *collection_rules("type", "query"),
            ],
        },
    ),
    timeouts=Timeouts(execution_s=15),
    presentation=Presentation(icon="music", group="Music"),
)
