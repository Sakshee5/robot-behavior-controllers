"""Convert Spotify responses to bounded, typed selections. Never expose raw provider data."""

import re

from .auth import LIBRARY_SCOPES, SpotifyError, client, failure
from .options import DEFAULT_PERIOD, SEARCH_LIMIT


def _item(raw, kind):
    if not isinstance(raw, dict) or raw.get("is_local") or raw.get("is_playable") is False:
        return
    key, title = raw.get("id"), raw.get("name")
    if not isinstance(key, str) or not re.fullmatch("[a-zA-Z0-9]{1,64}", key) or raw.get("restrictions"):
        return
    if not isinstance(title, str) or not title.strip():
        return
    if kind == "playlist":
        detail = (raw.get("owner") or {}).get("display_name") or ""
    elif kind == "artist":
        detail = ""
    else:
        artists = raw.get("artists") or []
        detail = ", ".join(a["name"].strip() for a in artists if isinstance(a, dict)
                           and isinstance(a.get("name"), str) and a["name"].strip())
        if not detail:
            return
    return {"id": key, "type": kind, "title": title.strip()[:200], "subtitle": str(detail)[:120]}


def _playlists(api, query):
    # Spotify has no search filter for just the user's own and followed playlists.
    offset = 0
    while True:
        page = api.current_user_playlists(limit=50, offset=offset)
        for raw in page["items"]:
            if raw and query.casefold() in (raw.get("name") or "").casefold():
                yield raw
        if not page.get("next") or not page["items"]:
            return
        offset += len(page["items"])


def lookup(kind, *, query="", limit=SEARCH_LIMIT, time_range=DEFAULT_PERIOD):
    api = client(LIBRARY_SCOPES.get(kind))
    if kind == "my_playlists":
        rows = _playlists(api, query)
        kind = "playlist"
    elif kind in LIBRARY_SCOPES:
        if kind == "top_tracks":
            rows = api.current_user_top_tracks(limit=limit, time_range=time_range)["items"]
        else:
            fetch = {"liked": api.current_user_saved_tracks, "recently_played": api.current_user_recently_played}[kind]
            rows = (entry.get("track") for entry in fetch(limit=limit)["items"] if entry)
        kind = "track"
    else:
        rows = api.search(q=query, type=kind, limit=limit)[kind + "s"]["items"]
        if not isinstance(rows, list):
            raise SpotifyError("invalid_spotify_response")
    results = {}
    for raw in rows:
        item = _item(raw, kind)
        if item:
            results.setdefault(item["id"], item)
            if len(results) == limit:
                break
    return list(results.values())


def search(channel, kind, options):
    try:
        channel.send(("results", lookup(kind, **options)))
    except Exception as exc:  # noqa: BLE001 - send only sanitized provider failures
        channel.send(("error", failure(exc)))
