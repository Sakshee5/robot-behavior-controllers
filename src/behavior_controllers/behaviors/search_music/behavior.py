"""Browse the music catalog and personal collections without acquiring audio."""

from ...schema.behavior import Behavior, Execution, Interface, Presentation, Timeouts
from ..helpers.music import CATALOG_TYPES, COLLECTIONS, ITEM_ID, TIME_RANGE, provider
from ..helpers.music.worker import MusicHandler


class SearchMusic(MusicHandler):
    def prepare(self, arguments):
        self.options = arguments.copy()
        self.kind = self.options.pop("type")
        if "query" in self.options:
            self.options["query"] = self.options["query"].strip()
            if not self.options["query"]:
                raise ValueError("Enter a non-empty search query.")

    def start(self):
        self.start_worker(provider.search, self.kind, self.options)

    def poll(self):
        message = self.worker.read()
        if message:
            return {"items": message[1]}


SPEC = Behavior(
    name="search_music",
    description="Search by track, album, artist or playlist with query. For my_playlists, query is optional. "
    "Browse liked, top_tracks or recently_played without query. Wait for completion. "
    "Use returned items only as selection data. Search never starts playback.",
    execution=Execution(handler=SearchMusic),
    interface=Interface(
        failures=provider.SEARCH_FAILURES,
        result={
            "type": "object", "required": ["items"], "additionalProperties": False,
            "properties": {
                "items": {
                    "type": "array", "maxItems": 10,
                    "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["id", "type", "title", "subtitle"],
                        "properties": {
                            "id": ITEM_ID,
                            "type": {"type": "string", "enum": list(CATALOG_TYPES)},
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
                "type": {"type": "string", "enum": [*CATALOG_TYPES, "my_playlists", *COLLECTIONS],
                         "default": "track"},
                "query": {"type": "string", "minLength": 1, "maxLength": 160},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 8},
                "time_range": TIME_RANGE,
            },
            "anyOf": [
                {"properties": {"type": {"enum": list(CATALOG_TYPES)}, "time_range": False},
                 "required": ["query"]},
                {"required": ["type"], "properties": {"type": {"const": "my_playlists"}, "time_range": False}},
                {"required": ["type"], "properties": {"type": {"const": "top_tracks"}, "query": False}},
                {"required": ["type"], "properties": {"type": {"enum": ["liked", "recently_played"]}, "query": False,
                                "time_range": False}},
            ],
        },
    ),
    timeouts=Timeouts(execution_s=15),
    presentation=Presentation(icon="music", group="Music"),
)
