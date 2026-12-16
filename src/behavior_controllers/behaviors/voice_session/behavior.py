"""One live conversation retains microphone input during speaker loans."""

from collections import deque

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import launch_service
from ...schema.dependencies import operation, stream
from ...schema.lifecycle import BehaviorFailure
from ...schema.triggers import on_event
from .audio import VoiceAudio
from .live import LiveWorker
from .tools import LampTools


class VoiceSession(BehaviorHandler):
    worker = None

    def start(self):
        self.microphone = self.ctx.interface("audio.input")
        self.speaker = self.ctx.interface("audio.stream")
        if not self.microphone.get("ordered"):
            raise BehaviorFailure("ordered_audio_required")
        self.lent = False
        self.pending_face = None
        self.pending_object = None
        self.reminders = deque(maxlen=64)
        self.just_woke = self.ctx.runtime.rest.mode == "waking"
        self.retries = 0
        self.connect()

    def connect(self):
        self.cursor = None
        self.audio = VoiceAudio(self.microphone["sample_rate"], self.speaker["sample_rate"], enabled=not self.lent)
        self.tools = LampTools(self.ctx)
        self.worker = LiveWorker(self.audio, self.tools)
        self.worker.start()

    def ready(self):
        return self.worker.connected.is_set() and self.cursor is not None

    def lend(self, resources, enabled):
        if "audio.output" in resources:
            self.audio.set_playback(not enabled)
            if enabled:
                super().close()  # Cancel and discard queued speech before transfer.
            self.lent = enabled

    def poll(self):
        for observation in self.ctx.observations():
            if observation.event == "reminder_due":
                self.reminders.append(observation.payload)
            if observation.event == "face_alert":
                self.pending_face = observation.observed_at
            if observation.event == "object_follow_started" and observation.source == "follow_object":
                self.pending_object = observation
        if not self.worker.active():
            if self.ctx.accepting_requests and self.retries < self.configuration["reconnects"]:
                self.retries += 1
                super().close()
                self.connect()
                return
            raise BehaviorFailure("voice_disconnected", str(self.worker.error or "Session ended"))
        if not self.worker.connected.is_set():
            return

        self.cursor, blocks = self.ctx.read_since("audio.input", self.cursor)
        self.audio.receive(blocks)
        if not self.lent:
            if self.operation is None:
                self.operation = self.ctx.start("audio.stream", {})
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
        if not self.lent and self.reminders:
            self.tools.commentary({"event": "reminder_due", "message": self.reminders.popleft()["message"]})
        if self.pending_face is not None:
            if 0 <= self.ctx.clock() - self.pending_face <= self.configuration["max_face_age_s"]:
                self.tools.commentary({"event": "face_alert", "speaker_available": not self.lent})
            self.pending_face = None
        if self.pending_object is not None:
            notice, self.pending_object = self.pending_object, None
            follow = self.tools.automatic_follow(notice.source_run_id)
            if (follow and follow.phase == "RUNNING"
                    and 0 <= self.ctx.clock() - notice.observed_at <= self.configuration["max_object_age_s"]):
                self.tools.commentary({"event": "object_alert", "object": notice.payload["object"],
                                       "behavior": follow.name, "run_id": follow.id, "status": "started",
                                       "speaker_available": not self.lent})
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
                self.reminders.clear()


SAMPLE_RATE = {"type": "integer", "minimum": 1}

SPEC = launch_service(
    "voice_session", VoiceSession, ready_timeout_s=30,
    description="Converse over live audio, respond to notices and delegate actions to enabled behaviors.",
    dependencies=(
        stream("audio.input", "mono-f32.v1", metadata={
            "required": ["ordered", "sample_rate"],
            "properties": {"ordered": {"const": True}, "sample_rate": SAMPLE_RATE},
        }),
        operation("audio.stream", output="audio-stream.v1", access="write", metadata={
            "required": ["sample_rate"], "properties": {"sample_rate": SAMPLE_RATE},
        }),
    ),
    listens=(on_event("face_alert"), on_event("object_follow_started"), on_event("reminder_due")),
    delegates=(
        "rest", "set_reminder", "list_reminders", "cancel_reminder", "point_at_object",
        "acknowledge", "blink", "curious", "dance_gangnam", "dance_stayin_alive",
        "dance_uptown_funk", "droop", "excited", "follow_object", "greet_person",
        "neutral", "pulse", "set_light", "shy", "spin", "stand", "search_music", "play_music",
    ),
    configuration={"max_face_age_s": 2, "max_object_age_s": 2, "reconnects": 2},
)
