"""Spotify catalog capabilities shared by the API client and behavior schemas."""

CATALOG_TYPES = ("track", "album", "artist", "playlist")
COLLECTION_SCOPES = {
    "liked": "user-library-read",
    "top_tracks": "user-top-read",
    "recently_played": "user-read-recently-played",
}
TIME_RANGES = {"short_term": "Last 4 weeks", "medium_term": "Last 6 months", "long_term": "Last year"}
DEFAULT_PERIOD = "medium_term"
PERIOD_SOURCES = {"top_tracks"}
PLAY_LIMIT = 20
MAX_PLAY_LIMIT = 50
SEARCH_LIMIT = 8
MAX_SEARCH_LIMIT = 10
