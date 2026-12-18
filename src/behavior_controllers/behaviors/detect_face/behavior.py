"""Publish current face targets independently of encounter notifications."""

from ...schema.behavior import Communication, Lifecycle, Timeouts, launch_service
from ...schema.dependencies import Dependencies, stream
from ..helpers.camera_worker import CAMERA_INVARIANTS
from ..helpers.face_target import FACE_SCENE
from .handler import DetectFace

SPEC = launch_service(
    name="detect_face",
    description="Update face positions for aiming and signal new encounters when a person faces the camera.",
    handler=DetectFace,
    configuration={"interval_s": 0.2, "max_scene_age_s": 2.0},
    dependencies=Dependencies(streams=(stream("camera.rgb", "bgr8.v1"),)),
    communication=Communication(
        provides=FACE_SCENE, emits={"face_alert": {"type": "object", "additionalProperties": False}}
    ),
    lifecycle=Lifecycle(invariants=CAMERA_INVARIANTS),
    timeouts=Timeouts(ready_s=5),
)
