from ...runtime.handler import BehaviorHandler
from ...schema.lifecycle import BehaviorFailure
from . import audius
from .player import StreamPlayer
from .worker import Worker


class MusicHandler(BehaviorHandler):
    worker = None

    def close(self):
        try:
            super().close()
        finally:
            if self.worker:
                self.worker.close()
                self.worker = None


class SearchMusic(MusicHandler):
    def prepare(self, arguments):
        self.query = arguments["query"].strip()
        if not self.query:
            raise ValueError("Enter a song title and optionally an artist")

    def start(self):
        self.worker = Worker(audius.search, self.query)

    def poll(self):
        message = self.worker.read()
        if message is not None:
            return {"tracks": message[1]}


class PlayMusic(MusicHandler):
    lent = False

    def prepare(self, arguments):
        self.sway = arguments.get("sway", False)
        self.track_id = arguments.get("track_id")
        if self.track_id is None:
            return
        # Only accept selections from this runtime's bounded history.
        receipt = self.ctx.runtime.history.get(arguments["search_id"])
        if not (
            receipt
            and receipt["name"] == "search_music"
            and receipt["status"] == "SUCCESS"
            and any(t["id"] == self.track_id for t in receipt["result"]["tracks"])
        ):
            raise BehaviorFailure("invalid_selection", "Search again and choose an available track")

    def start(self):
        rate = self.ctx.interface("stream_audio")["sample_rate"]
        if self.track_id is not None:
            self.worker = Worker(audius.stream, self.track_id, rate)
        self.player = StreamPlayer(self.worker, rate, self.ctx.clock, self.configuration["stall_s"])

    def suspend(self, resources):
        if self.operation is not None:
            stream = self.operation
            # Stop only the device. The bounded decoder queue can stay paused.
            self.stop_operation()
            try:
                self.player.checkpoint(stream.poll())
            except Exception as exc:
                raise BehaviorFailure("relinquish_failed", str(exc)) from exc
        self.lent = True

    def resume(self, resources):
        self.lent = False

    def poll(self):
        if self.lent:
            if self.ctx.has_optional("sway"):
                self.ctx.stop_optional("sway")
            return
        if self.operation is None:
            self.operation = self.ctx.start("stream_audio", {})
            self.player.open()
        state = self.player.poll(self.operation)
        if state == "finished":
            return {}
        if state == "playing" and self.sway:
            self.ctx.try_start("sway", {})
        elif self.ctx.has_optional("sway"):
            self.ctx.stop_optional("sway")
