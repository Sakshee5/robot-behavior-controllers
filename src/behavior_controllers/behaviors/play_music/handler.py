from ...schema.lifecycle import BehaviorFailure
from ..helpers.music import provider
from ..helpers.music.worker import MusicHandler


class PlayMusic(MusicHandler):
    def prepare(self, arguments):
        self.options = arguments.copy()
        self.sway = self.options.pop("sway", False)
        self.selection = None
        if self.options["source"] == "selection":
            self.options.pop("search_id")
            key = self.options.pop("item_id")
            items = self.ctx.results["search_id"]["items"]
            self.selection = next((item for item in items if item["id"] == key), None)
            if not self.selection:
                raise BehaviorFailure("invalid_selection", "Choose an item from the referenced search.")

    def start(self):
        self.start_worker(provider.play, self.selection, self.options, playback=True)
        self.progress = self.ctx.clock()
        self.playing = False

    def suspend(self, resources):
        self.worker.pause()
        self.playing = False

    def resume(self, resources):
        self.worker.resume()
        self.progress = self.ctx.clock()

    def poll(self):
        if self.ctx.lent_resources:
            if self.ctx.has_optional("sway"):
                self.ctx.stop_optional("sway")
            return
        message = self.worker.read()
        if message is not None:
            if message[0] == "end":
                return {}
            self.playing = message[0] == "playing"
            if self.playing:
                self.progress = self.ctx.clock()
        if self.ctx.clock() - self.progress >= self.configuration["stall_s"]:
            raise BehaviorFailure("music_stalled")
        if self.playing and self.sway:
            self.ctx.try_start("sway", {})
        elif self.ctx.has_optional("sway"):
            self.ctx.stop_optional("sway")
