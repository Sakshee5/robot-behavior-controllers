"""Spotify Web API discovery and local Soloist playback."""

from . import options
from .auth import FAILURES, SEARCH_FAILURES
from .catalog import search
from .receiver import manage_receiver
from .soloist import play

NAME = "Spotify"
PLAYER = "Spotify Soloist"
COLLECTIONS = tuple(options.COLLECTION_SCOPES)

__all__ = ["COLLECTIONS", "FAILURES", "NAME", "PLAYER", "SEARCH_FAILURES", "manage_receiver", "options", "play", "search"]
