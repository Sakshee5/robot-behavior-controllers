"""One live conversation retains microphone input during speaker loans."""

from behavior_adapter import schemas

from ...schema.behavior import (
    Communication,
    Interface,
    Timeouts,
    launch_service,
    seconds,
    settings,
)
from ...schema.dependencies import Dependencies, operation, stream
from ...schema.triggers import on_event
from .handler import VoiceSession
from .live import PERSONALITIES
from .tools import TRIPS

SPEC = launch_service(
    name="voice_session",
    description="Converse over live audio, respond to notices and delegate actions to enabled behaviors.",
    handler=VoiceSession,
    interface=Interface(
        failures={
            "ordered_audio_required": "The microphone does not provide ordered blocks.",
            "voice_disconnected": "The live voice connection ended.",
            "voice_playback_stopped": "Speaker playback ended unexpectedly.",
        }
    ),
    configuration=settings(
        identity={"type": "string", "minLength": 1, "maxLength": 300, "default": "a robot"},
        personality={"type": "string", "enum": sorted(PERSONALITIES), "default": "playful"},
        max_face_age_s=seconds(2),
        max_object_age_s=seconds(2),
        reconnects={"type": "integer", "minimum": 0, "default": 2},
    ),
    dependencies=Dependencies(
        streams=(
            stream(
                "audio.input",
                schemas.MONO_F32,
                metadata=schemas.audio_metadata(ordered=True),
            ),
        ),
        operations=(
            operation(
                "stream_audio",
                output=schemas.AUDIO_STREAM,
                access="write",
                metadata=schemas.audio_metadata(),
            ),
        ),
    ),
    communication=Communication(
        listens=(on_event("face_alert"), on_event("object_follow_started"), on_event("reminder_due")),
        delegates=(
            "rest",
            "set_reminder",
            "list_reminders",
            "cancel_reminder",
            "point_at_object",
            "acknowledge",
            "blink",
            "curious",
            "dance_gangnam",
            "dance_stayin_alive",
            "dance_uptown_funk",
            "droop",
            "excited",
            "follow_object",
            "greet_person",
            "neutral",
            "pulse",
            "set_light",
            "shy",
            "spin",
            "stand",
            "search_music",
            "play_music",
            "remember_place",
            "list_places",
            "where_am_i",
            *TRIPS,
        ),
    ),
    timeouts=Timeouts(ready_s=30),
)
