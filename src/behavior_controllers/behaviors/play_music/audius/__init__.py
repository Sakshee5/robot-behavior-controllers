"""Public Audius search and MP3 streaming. Only sanitized results cross the process boundary."""

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://api.audius.co/v1"
TRACK_ID = r"^[a-zA-Z0-9_-]{1,64}$"


PROVIDER_FAILURES = {
    "audius_rate_limited": "The music provider is rate limiting requests.",
    "audius_unavailable": "The music provider could not be reached.",
    "audius_timeout": "The music provider timed out.",
    "music_worker_stopped": "The music worker exited without a response.",
}
SEARCH_FAILURES = {**PROVIDER_FAILURES, "invalid_audius_response": "Search returned malformed data."}


class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or not url.hostname or url.username is not None:
            raise ValueError("Invalid stream redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(path):
    req = Request(BASE + path, headers={"User-Agent": "BehaviorControllers/0.1"})
    # urllib omits these headers from every redirect, including CDN requests.
    key = os.environ.get("AUDIUS_API_KEY")
    if key:
        req.add_unredirected_header("x-api-key", key)
    return build_opener(SecureRedirect()).open(req, timeout=6)


def tracks(data):
    results = []
    for track in data:
        if not isinstance(track, dict) or track.get("is_streamable") is not True:
            continue
        if any(track.get(k) for k in ("is_stream_gated", "is_unlisted", "is_delete", "stream_conditions")):
            continue
        if track.get("is_available") is False:
            continue
        key, title = track.get("id"), track.get("title")
        user = track.get("user")
        artist = user.get("name") if isinstance(user, dict) else None
        if not isinstance(key, str) or not re.fullmatch(TRACK_ID, key):
            continue
        if not all(isinstance(v, str) and v.strip() for v in (title, artist)):
            continue
        results.append({"id": key, "title": title[:200], "artist": artist[:120]})
        if len(results) == 8:
            break
    return results


def failure(exc):
    if isinstance(exc, HTTPError):
        exc.close()
        return "audius_rate_limited" if exc.code == 429 else "audius_unavailable"
    if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
        return "audius_timeout"
    if isinstance(exc, (URLError, OSError)):
        return "audius_unavailable"
    return "invalid_audius_response"


def search(queue, query):
    try:
        path = "/tracks/search?" + urlencode({"query": query, "limit": 12})
        with request(path) as response:
            data = json.loads(response.read(1024 * 1024))["data"]
            if not isinstance(data, list):
                raise ValueError("Invalid results")
        queue.put(("results", tracks(data)))
    except Exception as exc:
        queue.put(("error", failure(exc)))


def stream(queue, key, rate):
    try:
        with request(f"/tracks/{key}/stream") as response:
            for block in decode(response, rate):
                queue.put(("samples", block))
            if getattr(response, "length", None):
                raise OSError("Incomplete stream")
        queue.put(("end", None))
    except Exception as exc:
        # Third-party errors can contain signed URLs. Never forward their text.
        queue.put(("error", failure(exc) if isinstance(exc, (HTTPError, URLError, TimeoutError))
                   else "music_decode_failed"))


def decode(response, rate):
    import av
    import numpy as np

    resampler = av.AudioResampler(format="flt", layout="mono", rate=rate)
    fifo = av.AudioFifo()
    size = max(1, rate // 10)
    # Only accept MP3 bytes from this response. Never open a provider-supplied playlist or path.
    with av.open(response, mode="r", format="mp3") as source:
        for frame in source.decode(audio=0):
            frame.pts = None
            for output in resampler.resample(frame):
                fifo.write(output)
            while fifo.samples >= size:
                yield np.clip(fifo.read(size).to_ndarray().ravel(), -1, 1)
        for output in resampler.resample(None):
            fifo.write(output)
        if not fifo.samples_written:
            raise ValueError("Empty stream")
        while fifo.samples:
            yield np.clip(fifo.read(size, partial=True).to_ndarray().ravel(), -1, 1)
