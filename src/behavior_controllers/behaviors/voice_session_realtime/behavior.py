from ..helpers.voice.service_factory import voice_service
from .handler import RealtimeSession

SPEC = voice_service(
    "voice_session_realtime", RealtimeSession,
    model={"type": "string", "minLength": 1, "default": "gpt-realtime"},
)
