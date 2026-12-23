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
        self.user_paused = False
        self.last_position = None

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
        self.last_position = None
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
        if self.upcoming and state["item"]["uri"] == self.upcoming:
            self.current, self.upcoming = self.upcoming, None
        if self.context or len(self.uris) == 1 or self.options["repeat"] == "track":
            return
        # Only queue the next track. Never submit the rest of a cancelled collection.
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
                    if self.user_paused and state["item"]["uri"] != self.paused_item:
                        return False
                    self.paused_item = state["item"]["uri"]
                    return (sent or self.user_paused) and state["status"] == "paused"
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

    def wait_for(self, confirmed):
        # Most Soloist replies only confirm dispatch. Check the local receiver
        # before acknowledging the command or accepting the next adjustment.
        deadline = monotonic() + 1.5
        while True:
            state = self.device.state()
            if not self.matches(state) or state["status"] == "idle":
                raise SpotifyError("music_not_playing")
            if confirmed(state):
                return
            if monotonic() >= deadline:
                raise SpotifyError("soloist_timeout")
            sleep(.05)

    def set_volume(self, state, options):
        if "volume" in options:
            target = options["volume"]
        else:
            current = state.get("volume")
            if type(current) not in (int, float) or not 0 <= current <= 100:
                raise SpotifyError("volume_unavailable")
            target = max(0, min(100, round(current) + options["delta"]))
        self.device.command("set_volume", volume=target)
        self.wait_for(lambda s: s.get("volume") == target)
        return target

    def change_track(self, state, direction):
        if self.user_paused:
            raise SpotifyError("music_paused")
        current = state["item"]["uri"]
        if self.context:
            command = "skip_next" if direction == "next" else "skip_prev"
            actions = state.get("available_actions")
            if actions is not None and command not in actions:
                raise SpotifyError("track_unavailable")
            # Soloist can interpret Previous as Restart partway into a track.
            if (direction == "previous" and (actions is None or "seek" in actions)
                    and state.get("position", {}).get("position_ms", 0) > 0):
                self.device.command("seek", position_ms=0)
            self.device.command(command)
            self.wait_for(lambda s: s["status"] == "playing" and s["item"]["uri"] != current)
            return

        # Personal collections are bounded, ordered lists. Never skip into
        # unrelated Spotify history or autoplay beyond the selected batch.
        index = self.uris.index(current) + (1 if direction == "next" else -1)
        if len(self.uris) == 1 or (not 0 <= index < len(self.uris) and self.options["repeat"] != "context"):
            raise SpotifyError("track_unavailable")
        target = self.uris[index % len(self.uris)]
        if direction == "next" and self.upcoming == target:
            self.device.command("skip_next")
        else:
            # Previous and track-repeat have no guaranteed receiver queue entry.
            # Track the target even if a play acknowledgement is lost.
            queued, self.upcoming = self.upcoming, target
            try:
                self.device.command("play", uri=target)
            except SpotifyError as exc:
                if exc.args[0] == "soloist_rejected":
                    self.upcoming = queued
                raise
        self.wait_for(lambda s: s["status"] == "playing" and s["item"]["uri"] == target)

    def control(self, options):
        action = options["action"]
        state = self.device.state()
        expected = "paused" if self.user_paused else "playing"
        if (not self.matches(state) or state["status"] != expected
                or (self.user_paused and state["item"]["uri"] != self.paused_item)):
            raise SpotifyError("music_not_playing")
        result = {"action": action}
        if action == "volume":
            result["volume"] = self.set_volume(state, options)
        elif action in ("seek", "restart"):
            seconds = options["position_s"] if action == "seek" else 0
            self.device.command("seek", position_ms=seconds * 1000)
            result["position_s"] = seconds
        elif action in ("pause", "resume"):
            pause = action == "pause"
            if pause != self.user_paused:
                # A prior pause is not evidence that a late resume has stopped.
                if not pause:
                    self.confirmed = False
                try:
                    self.device.command("pause" if pause else "play")
                except SpotifyError as exc:
                    if exc.args[0] == "soloist_rejected":
                        self.confirmed = True  # The previous state still applies.
                    if exc.args[0] != "soloist_timeout":
                        raise
                status = "paused" if pause else "playing"
                self.wait_for(lambda s: s["status"] == status and s["item"]["uri"] == state["item"]["uri"])
                self.confirmed = True
                self.last_position = None
                self.user_paused = pause
                self.paused_item = state["item"]["uri"] if pause else None
        elif action in ("next", "previous"):
            self.change_track(state, action)
        else:
            raise SpotifyError("soloist_rejected")
        return result

    def playback_status(self, state):
        if not self.matches(state):
            return None
        if self.user_paused:
            # An external play cannot grant this run another speaker loan.
            if state["status"] == "paused" and state["item"]["uri"] == self.paused_item:
                return "user_paused"
            return None
        if state["status"] == "playing":
            if not self.confirmed:
                self.confirmed = True
                if self.paused_item is None:
                    self.configure()
            self.advance(state)
            position = state.get("position", {})
            if position.get("speed", 1) <= 0:
                return "buffering"
            if "position_ms" in position:
                marker = (state["item"]["uri"], position["position_ms"])
                if marker == self.last_position:
                    return "unchanged"
                self.last_position = marker
            return "playing"
        if state["status"] == "buffering" and self.confirmed:
            return "buffering"
        return None

    def monitor(self, channel):
        """Process user controls until the controller requests a loan or stop."""
        deadline = monotonic() + 8
        while True:
            if channel.poll(.7 if self.confirmed else .15):
                command = channel.recv()
                if isinstance(command, str):
                    return command
                try:
                    result = self.control(command)
                except Exception as exc:  # noqa: BLE001 - fail the control independently
                    channel.send(("control_error", failure(exc)))
                    if not self.confirmed:
                        # Leave active set. The common exit path must confirm
                        # a stop or report an unsafe receiver before release.
                        return "stop"
                else:
                    channel.send(("control_result", result))
            status = self.playback_status(self.device.state())
            if status:
                channel.send((status, None))
            elif self.confirmed:
                # External pause, selection, end of context, or Connect transfer.
                self.active = False
                return "stop"
            elif monotonic() >= deadline:
                raise SpotifyError("soloist_timeout")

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
                # A dance must not undo an explicit user pause.
                if not self.user_paused:
                    self.dispatch()
                else:
                    self.active = True
                    channel.send(("user_paused", None))
            else:
                self.begin()
                started = True
            command = self.monitor(channel)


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
