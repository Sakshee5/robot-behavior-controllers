from ..helpers.music import spotify
from ..helpers.music.worker import MusicHandler


class SearchMusic(MusicHandler):
    def prepare(self, arguments):
        self.options = arguments.copy()
        self.kind = self.options.pop("type")
        if "query" in self.options:
            self.options["query"] = self.options["query"].strip()
            if not self.options["query"]:
                raise ValueError("Enter a non-empty search query.")

    def start(self):
        self.start_worker(spotify.search, self.kind, self.options)

    def poll(self):
        message = self.worker.read()
        if message:
            return {"items": message[1]}
