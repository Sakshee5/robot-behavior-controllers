from ..helpers.voice.service_factory import voice_service
from .handler import LiveSession

SPEC = voice_service("voice_session_live", LiveSession)
