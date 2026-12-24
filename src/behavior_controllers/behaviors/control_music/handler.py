from ...runtime.handler import BehaviorHandler
from ...schema.lifecycle import BehaviorFailure
from ..helpers.music import MUSIC_SESSION


class ControlMusic(BehaviorHandler):
    def prepare(self, arguments):
        self.options = arguments
        self.session = self.ctx.output(MUSIC_SESSION.name)
        self.command = self.session.current

    def has_active_session(self):
        # A queued request must never migrate to a replacement session.
        return self.command is not None and self.session.current is self.command

    def start(self):
        if self.options["action"] == "resume" and self.ctx.authority != "explicit":
            raise BehaviorFailure("resume_requires_request")
        self.pending = self.command(self.options)

    def poll(self):
        if self.pending.done():
            return self.pending.result()
