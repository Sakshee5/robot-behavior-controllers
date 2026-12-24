from collections import deque

from ....runtime.handler import BehaviorHandler
from ....schema.lifecycle import BehaviorFailure
from .audio import VoiceAudio, playback_room


class VoiceSession(BehaviorHandler):
    worker = None

    def create_worker(self):
        raise NotImplementedError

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
        self.connect()

    def connect(self):
        self.cursor = None
        self.mic_retry_at = None
        self.audio = VoiceAudio(
            self.microphone["sample_rate"], self.speaker["sample_rate"], enabled=not self.ctx.lent_resources
        )
        self.worker = self.create_worker()
        self.worker.start()

    def ready(self):
        return self.worker.connected.is_set() and self.cursor is not None

    def suspend(self, resources):
        self.audio.set_playback(False)
        self.stop_operation()  # Cancel and discard queued speech before transfer.

    def resume(self, resources):
        if not self.ctx.lent_resources:
            self.audio.set_playback(True)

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
        speaker_available = not self.ctx.lent_resources
        if speaker_available:
            if self.operation is None:
                self.operation = self.ctx.start("stream_audio", {})
            speaker_state = self.operation.poll()
            if speaker_state["status"] != "running":
                raise BehaviorFailure("voice_playback_stopped", speaker_state["status"])
        if not self.ctx.can_trigger_actions:
            return
        self.activity_notices(speaker_available)
        self.audio.receive(blocks)
        if speaker_available:
            self.play_output(speaker_state)

        if self.tools.speech.is_set():
            self.tools.speech.clear()
            self.ctx.record("voice:Speech detected")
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

    def activity_notices(self, speaker_available):
        for fact in self.ctx.activities():
            if not fact.notice or self.ctx.clock() - fact.at > self.configuration["max_notice_age_s"]:
                continue
            # A goal can finish setup long after its tool response. Send step
            # transitions, but let the invoking session's tool deliver the result.
            own = fact.origin == self.ctx.name
            if own and fact.run_id == fact.root_id and fact.event == "ended":
                continue
            started = fact.event == "started"
            self.tools.commentary(dict(
                event=f"activity_{fact.event}", behavior=fact.name, run_id=fact.run_id,
                root_run_id=fact.root_id, origin=fact.origin, authority=fact.authority,
                description=fact.notice if started else f"{fact.name.replace('_', ' ')} {fact.event}",
                speaker_available=speaker_available, speech=fact.speech if started and not own else "silent",
                status=fact.status, reason=fact.reason, cancelled_by=fact.cancelled_by,
            ))

    def play_output(self, speaker_state):
        samples = self.audio.take_output(playback_room(speaker_state, self.audio.speaker_rate))
        if samples is not None:
            # Keep spontaneous gestures out of the middle of a spoken reply.
            self.ctx.sleep.last_activity = self.ctx.clock()
            self.operation.append(samples)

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
