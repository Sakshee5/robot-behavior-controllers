from collections import deque

from ...runtime.handler import BehaviorHandler
from ...schema.lifecycle import BehaviorFailure
from .audio import VoiceAudio
from .live import LiveWorker
from .tools import BehaviorTools


class VoiceSession(BehaviorHandler):
    worker = None

    def start(self):
        self.microphone = self.ctx.interface("audio.input")
        self.speaker = self.ctx.interface("stream_audio")
        if not self.microphone.get("ordered"):
            raise BehaviorFailure("ordered_audio_required")
        self.lent = False
        self.pending_notices = {}
        self.messages = deque(maxlen=64)
        self.just_woke = self.ctx.runtime.rest.mode == "waking"
        self.retries = 0
        self.connect()

    def connect(self):
        self.cursor = None
        self.audio = VoiceAudio(self.microphone["sample_rate"], self.speaker["sample_rate"], enabled=not self.lent)
        self.tools = BehaviorTools(self.ctx, self.configuration["identity"], self.configuration["personality"])
        self.worker = LiveWorker(self.audio, self.tools)
        self.worker.start()

    def ready(self):
        return self.worker.connected.is_set() and self.cursor is not None

    def suspend(self, resources):
        self.audio.set_playback(False)
        self.stop_operation()  # Cancel and discard queued speech before transfer.
        self.lent = True

    def resume(self, resources):
        self.audio.set_playback(True)
        self.lent = False

    def poll(self):
        for observation in self.ctx.observations():
            if "message" in observation.payload:
                # Spoken messages survive a speaker loan. Transient observations coalesce.
                self.messages.append((observation.event, observation.payload["message"]))
            else:
                self.pending_notices[observation.source, observation.event] = observation
        if not self.worker.active():
            if self.ctx.accepting_requests and self.retries < self.configuration["reconnects"]:
                self.retries += 1
                self.stop_operation()
                self.connect()
                return
            raise BehaviorFailure("voice_disconnected", str(self.worker.error or "Session ended"))
        if not self.worker.connected.is_set():
            return

        self.cursor, blocks = self.ctx.read_since("audio.input", self.cursor)
        self.audio.receive(blocks)
        if not self.lent:
            if self.operation is None:
                self.operation = self.ctx.start("stream_audio", {})
            if self.ctx.finished(self.operation):
                raise BehaviorFailure("voice_playback_stopped")
            samples = self.audio.take_output()
            if samples is not None:
                self.operation.append(samples)

        if self.tools.speech.is_set():
            self.tools.speech.clear()
            self.ctx.sleep.activity()
        if self.just_woke and self.ctx.runtime.rest.mode == "awake":
            self.tools.commentary({"event": "woke_up"})
            self.just_woke = False
        if not self.lent and self.messages:
            event, message = self.messages.popleft()
            self.tools.commentary({"event": event, "message": message})
        for notice in self.pending_notices.values():
            source = self.ctx.runtime.active.get(notice.source_run_id)
            if (not source or source.cancel_reason or source.phase != "RUNNING"
                    or not 0 <= self.ctx.clock() - notice.observed_at <= self.configuration["max_notice_age_s"]):
                continue
            schema = source.spec.communication.emits[notice.event]
            data = {"event": notice.event, "speaker_available": not self.lent,
                    "description": schema.get("description", source.spec.description), "payload": notice.payload}
            if not source.spec.launch:
                data.update(behavior=source.name, run_id=source.id)
            self.tools.commentary(data)
        self.pending_notices.clear()
        if self.ctx.accepting_requests:
            self.tools.service()

    def close(self):
        try:
            super().close()
        finally:
            if self.worker is not None:
                self.worker.close()
                # Drop buffered audio, pending tool calls and the old conversation.
                self.worker = self.tools = self.audio = None
                self.messages.clear()
                self.pending_notices.clear()
