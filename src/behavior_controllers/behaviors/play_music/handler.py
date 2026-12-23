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
        self.start_worker(provider.play, self.selection, self.options)
        self.progress = self.ctx.clock()
        self.status = "starting"

    def suspend(self, resources):
        self.worker.pause()
        self.status = "suspended"

    def resume(self, resources):
        self.worker.resume()
        self.progress = self.ctx.clock()

    def control(self, options):
        if options["action"] != "resume" or self.ctx.suspension_reason != "voluntary":
            return self.worker.control(options)
        self.ctx.resume()
        try:
            pending = self.worker.control(options)
        except BehaviorFailure:
            # The command never entered the pipe. Playback is still paused.
            self.ctx.suspend()
            raise
        self.status = "resuming"
        self.progress = self.ctx.clock()
        return pending

    def update_status(self, kind, value):
        if kind == "control_result":
            # The worker verifies the receiver before acknowledging these commands.
            kind = {"pause": "user_paused", "resume": "playing"}.get(value["action"])
        elif self.status == "resuming":
            # A paused snapshot can still be in the pipe from before resume.
            # On failure wait for fresh receiver state before returning audio.
            if kind == "user_paused":
                return
            if kind == "control_error":
                self.status = "buffering"
        if kind in ("playing", "buffering", "user_paused"):
            self.status = kind
            if kind != "buffering":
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
            self.update_status(*message)
        if self.status == "user_paused":
            self.ctx.suspend()
            return
        if self.ctx.clock() - self.progress >= self.configuration["stall_s"]:
            raise BehaviorFailure("music_stalled")
        if self.status == "playing" and self.sway:
            self.ctx.try_start("sway", {})
        elif self.sway:
            self.ctx.stop_optional("sway")
