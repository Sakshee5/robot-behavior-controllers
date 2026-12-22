import logging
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
        self.pending_notices = {}
        self.messages = deque(maxlen=64)
        self.just_woke = self.ctx.device_mode == "waking"
        self.mic_retry_delays = iter((.1, .2, .4, .8, 1.6))
        self.retries = 0
        self.on_demand = self.microphone.get("on_demand", False)
        self.cursor = None
        self.unavailable = False
        if not self.on_demand:
            self.connect()

    def connect(self):
        if not self.on_demand:
            self.cursor = None
        self.mic_retry_at = None
        self.audio = VoiceAudio(
            self.microphone["sample_rate"], self.speaker["sample_rate"], enabled=not self.ctx.lent_resources
        )
        self.tools = BehaviorTools(self.ctx, self.configuration["identity"], self.configuration["personality"])
        self.worker = LiveWorker(self.audio, self.tools)
        self.worker.start()

    def ready(self):
        return self.on_demand or (self.worker.connected.is_set() and self.cursor is not None)

    def suspend(self, resources):
        if self.worker:
            self.audio.set_playback(False)
        self.stop_operation()  # Cancel and discard queued speech before transfer.

    def resume(self, resources):
        if self.worker and not self.ctx.lent_resources:
            self.audio.set_playback(True)

    def demand_input(self):
        # Opt-in microphones reserve cursor zero for a closed conversation.
        cursor, blocks = self.ctx.read_since("audio.input", self.cursor)
        if cursor == 0:
            if self.worker:
                self.close()
            self.cursor = None
            self.unavailable = False
            self.retries = 0
            return
        self.cursor = cursor
        if self.unavailable:
            return
        if not self.worker:
            try:
                self.connect()
            except ValueError as exc:
                self.end_conversation(exc)
            return
        return blocks

    def end_conversation(self, error):
        logging.getLogger(__name__).warning("Voice session ended (%s). Check GPT-Live access and OPENAI_API_KEY.",
                                            type(error).__name__)
        self.close()
        self.unavailable = True

    def poll(self):
        if self.on_demand:
            blocks = self.demand_input()
            if blocks is None:
                return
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
            if self.on_demand:
                return self.end_conversation(self.worker.error)
            raise BehaviorFailure("voice_disconnected", str(self.worker.error or "Session ended"))
        if not self.worker.connected.is_set():
            return

        if not self.on_demand:
            blocks = self.read_microphone()
            if blocks is None:
                return
        speaker_available = not self.ctx.lent_resources
        if speaker_available:
            if self.operation is None:
                self.operation = self.ctx.start("stream_audio", {})
            if self.ctx.finished(self.operation):
                raise BehaviorFailure("voice_playback_stopped")
        if not self.ctx.can_trigger_actions:
            return
        self.audio.receive(blocks)
        if speaker_available:
            samples = self.audio.take_output()
            if samples is not None:
                self.operation.append(samples)

        if self.tools.speech.is_set():
            self.tools.speech.clear()
            self.ctx.sleep.activity()
        if self.just_woke:
            self.tools.commentary({"event": "woke_up"})
            self.just_woke = False
        if speaker_available and self.messages:
            event, message = self.messages.popleft()
            self.tools.commentary({"event": event, "message": message})
        for notice in self.pending_notices.values():
            source = self.ctx.event_source(notice)
            if (not source
                    or not 0 <= self.ctx.clock() - notice.observed_at <= self.configuration["max_notice_age_s"]):
                continue
            schema = source.communication.emits[notice.event]
            data = {"event": notice.event, "speaker_available": speaker_available,
                    "description": schema.get("description", source.description), "payload": notice.payload}
            if not source.launch:
                data.update(behavior=source.name, run_id=notice.source_run_id)
            self.tools.commentary(data)
        self.pending_notices.clear()
        self.tools.service()

    def read_microphone(self):
        if self.mic_retry_at is not None and self.ctx.clock() < self.mic_retry_at:
            return
        waking = self.ctx.device_mode == "waking"
        try:
            # Probe at the live edge through the first awake tick. Do not
            # forward speech captured while other services were starting.
            cursor = None if self.just_woke else self.cursor
            self.cursor, blocks = self.ctx.read_since("audio.input", cursor)
        except RuntimeError:
            # A reopened microphone can briefly lack recent samples. Back off
            # at the live edge and preserve the adapter error if it persists.
            delay = next(self.mic_retry_delays, None) if waking else None
            if delay is None:
                raise
            self.cursor = None
            self.mic_retry_at = self.ctx.clock() + delay
            return
        self.mic_retry_at = None
        return blocks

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
