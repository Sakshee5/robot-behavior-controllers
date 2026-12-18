from ...runtime.handler import BehaviorHandler
from ...schema.lifecycle import BehaviorFailure
from . import audius
from .player import StreamPlayer, demo_samples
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
    player = None

    def prepare(self, arguments):
        self.sway = arguments["sway"] and self.ctx.available("sway")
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
        if self.track_id is None:
            rate = self.ctx.interface("play_audio")["sample_rate"]
            samples = demo_samples(rate)
            # The clip handle has no progress counter. Allow its full duration plus stall tolerance.
            self.demo_deadline = self.ctx.clock() + len(samples) / rate + self.configuration["stall_s"]
            self.operation = self.ctx.start("play_audio", {"samples": samples})
        else:
            rate = self.ctx.interface("stream_audio")["sample_rate"]
            self.worker = Worker(audius.stream, self.track_id, rate)
            self.operation = self.ctx.start("stream_audio", {})
            self.player = StreamPlayer(
                self.operation, self.worker, rate, self.ctx.clock, self.configuration["stall_s"]
            )

    def poll(self):
        if self.player:
            state = self.player.poll()
        else:
            state = "finished" if self.ctx.finished(self.operation) else "playing"
            if state == "playing" and self.ctx.clock() >= self.demo_deadline:
                raise BehaviorFailure("music_stalled")
        if state == "finished":
            return {}
        if state == "playing" and self.sway:
            self.ctx.try_start("sway", {})
        elif self.ctx.has_optional("sway"):
            self.ctx.stop_optional("sway")
