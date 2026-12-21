"""Publish current face targets independently of encounter notifications."""

from behavior_adapter import schemas

from ...schema.behavior import (
    Communication,
    Interface,
    Lifecycle,
    Timeouts,
    launch_service,
    seconds,
    settings,
)
from ...schema.dependencies import Dependencies, stream
from ..helpers.camera_worker import CAMERA_FAILURES, CAMERA_INVARIANTS
from ..helpers.face_target import FACE_SCENE
from .handler import DetectFace

SPEC = launch_service(
    name="detect_face",
    description="Update face positions for aiming and signal new encounters when a person faces the camera.",
    handler=DetectFace,
    interface=Interface(failures=CAMERA_FAILURES),
    configuration=settings(interval_s=seconds(0.2), max_scene_age_s=seconds(2.0)),
    dependencies=Dependencies(streams=(stream("camera.rgb", schemas.BGR8),)),
    communication=Communication(
        provides=FACE_SCENE,
        emits={"face_alert": {
            "type": "object", "additionalProperties": False,
            "description": "Someone is facing the camera. Offer a brief spoken greeting if appropriate.",
        }},
    ),
    lifecycle=Lifecycle(invariants=CAMERA_INVARIANTS),
    timeouts=Timeouts(ready_s=5),
)
