"""Timestamped scene producer. A scene with no matches is healthy."""

from ...schema.behavior import launch_service
from ...schema.dependencies import DependencyCheck, stream
from ..helpers.camera_worker import CAMERA_INVARIANTS
from ..helpers.object_target import OBJECT_ARGS
from .handler import Detect

SPEC = launch_service(
    "detect_objects",
    Detect,
    description=(
        "Track objects across camera frames for pointing and following. "
        "Signal sustained sightings of configured targets for automatic following."
    ),
    invariants=CAMERA_INVARIANTS,
    dependencies=(
        stream("camera.rgb", "bgr8.v1"),
        DependencyCheck("model", "object_detector"),
    ),
    provides="object-tracks.v1",
    emits={"object_alert": OBJECT_ARGS},
    ready_timeout_s=8,
    configuration={"interval_s": 0.12, "max_scene_age_s": 2.0, "alert_objects": ["book"],
                   "alert_dwell_s": 0.75, "alert_absence_s": 3.0, "alert_fresh_s": 0.5},
)
