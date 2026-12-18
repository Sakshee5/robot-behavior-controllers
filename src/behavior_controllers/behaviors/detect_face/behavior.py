"""Publish current face targets independently of encounter notifications."""

from ...schema.behavior import launch_service
from ...schema.dependencies import stream
from ..helpers.camera_worker import CAMERA_INVARIANTS
from ..helpers.face_target import FACE_SCENE
from .handler import DetectFace

SPEC = launch_service(
    "detect_face", DetectFace, ready_timeout_s=5,
    invariants=CAMERA_INVARIANTS,
    description="Update face positions for aiming and signal new encounters when a person faces the camera.",
    dependencies=(stream("camera.rgb", "bgr8.v1"),),
    provides=FACE_SCENE,
    emits={"face_alert": {"type": "object", "additionalProperties": False}},
    configuration={"interval_s": 0.2, "max_scene_age_s": 2.0},
)
