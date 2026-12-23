"""Music catalog and player binding shared by all music behaviors."""

from . import spotify as provider

__all__ = ["CATALOG_TYPES", "COLLECTIONS", "ITEM_ID", "TIME_RANGE", "provider"]

CATALOG_TYPES = ("track", "album", "artist", "playlist")
COLLECTIONS = ("liked", "top_tracks", "recently_played")
TIME_RANGE = {"type": "string", "enum": ["short_term", "medium_term", "long_term"],
              "description": "For top_tracks only. About four weeks, six months (default), or a year."}
ITEM_ID = {"type": "string", "minLength": 1, "maxLength": 128}
