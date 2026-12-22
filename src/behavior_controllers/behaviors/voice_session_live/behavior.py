from ..helpers.voice.behavior import voice_service
from .handler import LiveSession
from .live import PERSONALITIES

SPEC = voice_service("voice_session_live", LiveSession, PERSONALITIES)
