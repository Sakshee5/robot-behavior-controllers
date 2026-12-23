"""Read-only Spotify catalog and library authorization. Only login may open a browser."""

import logging
import os
import re
import secrets
from pathlib import Path

from filelock import FileLock
from spotipy import Spotify, SpotifyException
from spotipy.cache_handler import CacheFileHandler
from spotipy.exceptions import SpotifyOauthError
from spotipy.oauth2 import SpotifyPKCE

from .options import COLLECTION_SCOPES

REDIRECT = "http://127.0.0.1:8888/callback"
LIBRARY_SCOPES = {
    **COLLECTION_SCOPES,
    "my_playlists": "playlist-read-private playlist-read-collaborative",
}
SCOPES = " ".join(LIBRARY_SCOPES.values())
SEARCH_FAILURES = {
    "spotify_not_configured": "Set SPOTIFY_CLIENT_ID in .env and run uv run spotify-login.",
    "spotify_login_required": "Run uv run spotify-login to authorize Spotify.",
    "spotify_forbidden": "Check Spotify Premium, app access and device permissions.",
    "spotify_rate_limited": "Spotify is rate limiting requests. Try again later.",
    "spotify_unavailable": "Could not reach Spotify.",
    "invalid_spotify_response": "Spotify returned an invalid response.",
    "music_worker_stopped": "The music worker exited without a response.",
}

SOLOIST_FAILURES = {
    "soloist_offline": "Check Soloist setup and restart the controller. External receivers need --ws 127.0.0.1:0.",
    "soloist_unpaired": "Select the Soloist speaker in Spotify Connect to pair it.",
    "soloist_rejected": "Soloist rejected a playback command.",
    "soloist_timeout": "Soloist did not confirm the command in time.",
}

CONTROL_FAILURES = {
    **SOLOIST_FAILURES,
    "invalid_spotify_response": SEARCH_FAILURES["invalid_spotify_response"],
    "spotify_unavailable": SEARCH_FAILURES["spotify_unavailable"],
    "music_not_playing": "No music is currently playing on the local receiver.",
    "track_unavailable": "There is no track in that direction in this selection.",
    "music_paused": "Resume playback before changing tracks.",
    "volume_unavailable": "Could not read the current music volume.",
    "control_busy": "A previous music command is still pending.",
    "music_worker_stopped": SEARCH_FAILURES["music_worker_stopped"],
}

FAILURES = {
    **SEARCH_FAILURES,
    **SOLOIST_FAILURES,
    "empty_collection": "No playable tracks were found in that collection.",
}


class SpotifyError(Exception):
    """Safe failure code for a controller receipt."""


def authorization(scope=SCOPES):
    client_id = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", client_id):
        raise SpotifyError("spotify_not_configured")
    directory = Path.home() / ".behavior_controllers"
    directory.mkdir(mode=0o700, exist_ok=True)
    cache = CacheFileHandler(cache_path=str(directory / f"spotify-{client_id}.json"))
    # Spotipy debug logging can include access tokens and request bodies.
    logging.getLogger("spotipy").setLevel(logging.CRITICAL)
    return SpotifyPKCE(client_id=client_id, redirect_uri=REDIRECT, scope=scope,
                       state=secrets.token_urlsafe(32), cache_handler=cache, requests_timeout=5)


class CachedAuth:
    def __init__(self, scope=None):
        self.auth = authorization(scope)

    def get_access_token(self, as_dict=False):
        # Search and playback workers may both notice an expired token.
        cache = self.auth.cache_handler
        with FileLock(cache.cache_path + ".lock", timeout=5):
            token = self.auth.validate_token(cache.get_cached_token())
            if not token:
                raise SpotifyError("spotify_login_required")
            return token if as_dict else token["access_token"]


def client(scope=None):
    return Spotify(auth_manager=CachedAuth(scope), requests_timeout=3, retries=0, status_retries=0)


def failure(exc):
    if isinstance(exc, SpotifyError):
        return exc.args[0]
    if isinstance(exc, SpotifyOauthError):
        return "spotify_login_required"
    if isinstance(exc, SpotifyException):
        return {401: "spotify_login_required", 403: "spotify_forbidden",
                429: "spotify_rate_limited"}.get(
                    exc.http_status, "spotify_unavailable")
    if isinstance(exc, OSError):
        return "spotify_unavailable"
    return "invalid_spotify_response"


def login():
    from dotenv import load_dotenv

    load_dotenv(Path.cwd() / ".env", override=False, encoding="utf-8-sig")
    try:
        auth = authorization()
        print(f"Sign in to Spotify in your browser. The app redirect URI must be {REDIRECT}.")
        token = auth.get_access_token(check_cache=False)
        if (auth.cache_handler.get_cached_token() or {}).get("access_token") != token:
            raise SystemExit("Could not save Spotify credentials in your home directory.")
    except Exception as exc:  # noqa: BLE001 - do not print raw OAuth errors
        raise SystemExit(SEARCH_FAILURES[failure(exc)]) from None
    print("Spotify connected. Select your Soloist speaker in Spotify Connect for initial pairing.")
