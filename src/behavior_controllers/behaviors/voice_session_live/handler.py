from ..helpers.voice.handler import VoiceSession
from .live import LiveWorker
from .tools import BehaviorTools


class LiveSession(VoiceSession):
    def create_worker(self):
        self.tools = BehaviorTools(self.ctx, self.configuration["identity"], self.configuration["personality"])
        return LiveWorker(self.audio, self.tools)
