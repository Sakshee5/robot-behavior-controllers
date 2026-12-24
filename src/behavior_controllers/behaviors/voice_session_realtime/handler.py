from ..helpers.voice.base_session import VoiceSession
from .playback import Playback
from .realtime import RealtimeWorker
from .tools import RealtimeTools


class RealtimeSession(VoiceSession):
    def create_worker(self):
        self.tools = RealtimeTools(self.ctx, self.configuration["identity"], self.configuration["prompt_set"])
        self.playback = Playback(self.audio)
        return RealtimeWorker(self.audio, self.tools, self.configuration["model"], self.playback)

    def play_output(self, speaker_state):
        self.playback.write(self.operation, speaker_state)

    def suspend(self, resources):
        self.audio.set_playback(False)
        self.playback.discard(self.operation)
        self.stop_operation()
