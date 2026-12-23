"""Spotify Web API discovery and local Soloist playback."""

from . import options
from .auth import CONTROL_FAILURES, FAILURES, SEARCH_FAILURES
from .catalog import search
from .receiver import manage_receiver
from .soloist import play

NAME = "Spotify"
PLAYER = "Spotify Soloist"
COLLECTIONS = tuple(options.COLLECTION_SCOPES)

__all__ = ["COLLECTIONS", "CONTROL_FAILURES", "FAILURES", "NAME", "PLAYER", "SEARCH_FAILURES",
           "manage_receiver", "options", "play", "search"]
