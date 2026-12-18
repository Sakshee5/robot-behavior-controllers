"""One live conversation retains microphone input during speaker loans."""

from ...schema.behavior import launch_service
from ...schema.dependencies import operation, stream
from ...schema.triggers import on_event
from .handler import VoiceSession

SAMPLE_RATE = {"type": "integer", "minimum": 1}

SPEC = launch_service(
    "voice_session", VoiceSession, ready_timeout_s=30,
    description="Converse over live audio, respond to notices and delegate actions to enabled behaviors.",
    dependencies=(
        stream("audio.input", "mono-f32.v1", metadata={
            "required": ["ordered", "sample_rate"],
            "properties": {"ordered": {"const": True}, "sample_rate": SAMPLE_RATE},
        }),
        operation("stream_audio", output="audio-stream.v1", access="write", metadata={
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
