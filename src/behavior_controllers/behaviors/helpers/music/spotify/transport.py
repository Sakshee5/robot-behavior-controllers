"""Loopback-only Soloist WebSocket protocol. No cloud token travels over this socket."""

import json
import os
import sys
from pathlib import Path
from time import monotonic

from websockets.sync.client import connect

from .auth import SpotifyError


def data_directory():
    if os.getenv("SOLOIST_DATA_DIR"):
        return Path(os.environ["SOLOIST_DATA_DIR"]).expanduser()
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "soloist" / "data"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/soloist"
    if os.getenv("STATE_DIRECTORY"):
        return Path(os.environ["STATE_DIRECTORY"])
    return Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "soloist"


def connection():
    try:
        directory = data_directory()
        if (directory / "ws.addr").read_text().strip() != "127.0.0.1":
            raise SpotifyError("soloist_offline")
        port = int((directory / "ws.port").read_text().strip())
        return connect(f"ws://127.0.0.1:{port}", proxy=None, open_timeout=2, close_timeout=.3)
    except Exception as exc:
        raise SpotifyError("soloist_offline") from exc


class Soloist:
    def __init__(self, socket):
        self.socket = socket
        self._receive("auth_state")
        # Logged-in connections receive one initial snapshot before any replies.
        self._receive("playback_state")

    def _receive(self, event, command=None):
        deadline = monotonic() + 2
        while (remaining := deadline - monotonic()) > 0:
            try:
                data = json.loads(self.socket.recv(timeout=remaining))
            except TimeoutError:
                break
            except Exception as exc:
                raise SpotifyError("soloist_offline") from exc
            kind = data["type"]
            if kind == "auth_state" and not data["logged_in"]:
                raise SpotifyError("soloist_unpaired")
            if kind == "error":
                raise SpotifyError("soloist_rejected")
            if kind == event and (command is None or data.get("command") == command):
                return data
        raise SpotifyError("soloist_timeout")

    def command(self, name, **fields):
        self.socket.send(json.dumps({"type": "command", "command": name, **fields}))
        event = {"get_auth_state": "auth_state", "get_state": "playback_state"}.get(name)
        if event:
            return self._receive(event)
        return self._receive("command_result", name)

    def state(self):
        # Drain asynchronous updates before asking for a fresh full snapshot.
        self.command("get_auth_state")
        return self.command("get_state")
