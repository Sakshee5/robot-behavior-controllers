"""One live conversation retains microphone input during speaker loans."""

from behavior_adapter import schemas

from ....schema.behavior import (
    Communication,
    Interface,
    Timeouts,
    launch_service,
    seconds,
    settings,
)
from ....schema.dependencies import Dependencies, operation, stream
from ....schema.triggers import on_event


def voice_service(name, handler, personalities, **options):
    return launch_service(
        name=name,
        description="Converse over live audio, respond to notices and delegate actions to enabled behaviors.",
        handler=handler,
        interface=Interface(
            failures={
                "ordered_audio_required": "The microphone does not provide ordered blocks.",
                "voice_disconnected": "The live voice connection ended.",
                "voice_playback_stopped": "Speaker playback ended unexpectedly.",
            }
        ),
        configuration=settings(
            identity={"type": "string", "minLength": 1, "maxLength": 300, "default": "a robot"},
            personality={"type": "string", "enum": sorted(personalities), "default": "playful"},
            max_notice_age_s=seconds(2),
            reconnects={"type": "integer", "minimum": 0, "default": 2},
            **options,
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
        communication=Communication(controls_runs=True, listens=(
            on_event("face_alert"), on_event("object_follow_started"), on_event("reminder_due"),
        )),
        timeouts=Timeouts(ready_s=30),
    )
