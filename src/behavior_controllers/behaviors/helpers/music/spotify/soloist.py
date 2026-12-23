"""One local Soloist session. All playback commands stay on the paired receiver."""

from random import shuffle
from time import monotonic, sleep

from .auth import SpotifyError, failure
from .catalog import lookup
from .options import DEFAULT_PERIOD, PLAY_LIMIT
from .transport import Soloist, connection


def targets(selection, options):
    if selection:
        return [f"spotify:{selection['type']}:{selection['id']}"]
    rows = lookup(options["source"], limit=options.get("limit", PLAY_LIMIT),
                  time_range=options.get("time_range", DEFAULT_PERIOD))
    if not rows:
        raise SpotifyError("empty_collection")
    uris = ["spotify:track:" + row["id"] for row in rows]
    if options["shuffle"]:
        shuffle(uris)
    return uris


class Player:
    def __init__(self, device, uris, options):
        self.device = device
        self.uris = uris
        self.options = options
        self.context = not uris[0].startswith("spotify:track:")
        self.current = uris[0]
        self.upcoming = None
        self.active = False
        self.confirmed = False
        self.paused_item = None

    def matches(self, state):
        entity = state["context" if self.context else "item"]
        return state["is_active"] and bool(entity.get("uri")) and entity["uri"] in (self.current, self.upcoming)

    def begin(self):
        if not self.device.state()["is_active"]:
            self.device.command("activate")
            deadline = monotonic() + 2
            while not self.device.state()["is_active"]:
                if monotonic() >= deadline:
                    raise SpotifyError("soloist_timeout")
                sleep(.1)
        if "volume" in self.options:
            self.device.command("set_volume", volume=self.options["volume"])
        self.dispatch(uri=self.current)

    def dispatch(self, **fields):
        # A lost reply does not mean Soloist ignored the command. From here
        # cleanup must verify the receiver, including on resume.
        self.active = True
        self.confirmed = False
        try:
            self.device.command("play", **fields)
        except SpotifyError as exc:
            if exc.args[0] == "soloist_rejected":
                self.active = False
            raise

    def configure(self):
        repeat = self.options["repeat"]
        # For bounded lists we own the order. Soloist handles native album/playlist contexts.
        if self.context:
            self.device.command("set_shuffle", enabled=self.options["shuffle"])
        track = repeat == "track" or (repeat == "context" and not self.context and len(self.uris) == 1)
        if track:
            self.device.command("set_repeat_context", enabled=False)
            self.device.command("set_repeat_track", enabled=True)
        else:
            self.device.command("set_repeat_track", enabled=False)
            self.device.command("set_repeat_context", enabled=self.context and repeat == "context")

    def advance(self, state):
        if self.context or len(self.uris) == 1 or self.options["repeat"] == "track":
            return
        # Only queue the next track. Never submit the rest of a cancelled collection.
        if self.upcoming and state["item"]["uri"] == self.upcoming:
            self.current, self.upcoming = self.upcoming, None
        if self.upcoming is None:
            index = self.uris.index(self.current) + 1
            if index == len(self.uris) and self.options["repeat"] != "context":
                return
            self.upcoming = self.uris[index % len(self.uris)]
            self.device.command("add_to_queue", uri=self.upcoming)

    def pause(self):
        # Dispatch is asynchronous. Confirm a pause before lending audio to a dance.
        deadline = monotonic() + 2
        sent = False
        while self.active:
            state = self.device.state()
            if self.matches(state):
                if state["status"] in ("idle", "paused") and (self.confirmed or sent):
                    self.active = False
                    self.paused_item = state["item"]["uri"]
                    return sent and state["status"] == "paused"
                if not sent and state["status"] in ("playing", "buffering"):
                    self.device.command("pause")
                    sent = True
            elif self.confirmed or sent:
                self.active = False
                return False
            if monotonic() >= deadline:
                raise SpotifyError("soloist_timeout")
            sleep(.08)
        return False

    def run(self, channel):
        # A pause or Stop can follow the start grant before the first command.
        command = channel.recv() if channel.poll() else "start"
        started = False
        while command != "stop":
            if command == "pause":
                if started and not self.pause():
                    return
                channel.send(("paused", None))
                if channel.recv() != "resume":
                    return
            if started:
                state = self.device.state()
                if (not self.matches(state) or state["status"] != "paused"
                        or state["item"]["uri"] != self.paused_item):
                    return
                self.dispatch()
            else:
                self.begin()
                started = True
            deadline = monotonic() + 8
            while not channel.poll(.7 if self.confirmed else .15):
                state = self.device.state()
                if self.matches(state) and state["status"] == "playing":
                    if not self.confirmed:
                        self.confirmed = True
                        if self.paused_item is None:
                            self.configure()
                    self.advance(state)
                    moving = state.get("position", {}).get("speed", 1) > 0
                    channel.send(("playing" if moving else "buffering", None))
                elif not self.confirmed:
                    if monotonic() >= deadline:
                        raise SpotifyError("soloist_timeout")
                elif self.matches(state) and state["status"] == "buffering":
                    channel.send(("buffering", None))
                else:
                    # Manual pause, external selection, end of context, or Connect transfer.
                    self.active = False
                    return
            command = channel.recv()


def play(channel, selection, options):
    result = None
    try:
        uris = targets(selection, options)
        with connection() as socket:
            player = Player(Soloist(socket), uris, options)
            channel.send(("request_start", None))
            if channel.recv() != "start":
                return
            try:
                player.run(channel)
            except Exception as exc:  # noqa: BLE001 - attempt to stop even after a malformed reply
                result = ("error", failure(exc))
            if player.active:
                try:
                    player.pause()
                except Exception:  # noqa: BLE001 - unconfirmed cleanup must fault the controller
                    result = ("unsafe", None)
    except Exception as exc:  # noqa: BLE001 - preserve an unsafe stop even if socket close fails
        if result is None:
            result = ("error", failure(exc))
    # The controller may reap the worker immediately after its final message.
    channel.send(result or ("end", None))
