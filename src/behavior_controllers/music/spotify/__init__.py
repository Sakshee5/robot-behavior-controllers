"""Spotify Web API discovery and local Soloist playback."""

from .auth import FAILURES, SEARCH_FAILURES
from .catalog import search
from .soloist import play

__all__ = ["FAILURES", "SEARCH_FAILURES", "play", "search"]
