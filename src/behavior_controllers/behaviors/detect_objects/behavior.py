"""Timestamped scene producer. A scene with no matches is healthy."""

from ...schema.behavior import Communication, Lifecycle, Timeouts, launch_service
from ...schema.dependencies import Dependencies, DependencyCheck, stream
from ..helpers.camera_worker import CAMERA_INVARIANTS
from ..helpers.object_target import OBJECT_ARGS
from .handler import Detect

SPEC = launch_service(
    name="detect_objects",
    description="Track objects across camera frames for pointing and following. "
    "Signal sustained sightings of configured targets for automatic following.",
    handler=Detect,
    configuration={
        "interval_s": 0.12,
        "max_scene_age_s": 2.0,
        "alert_objects": ["book"],
        "alert_dwell_s": 0.75,
        "alert_absence_s": 3.0,
        "alert_fresh_s": 0.5,
    },
    dependencies=Dependencies(
        streams=(stream("camera.rgb", "bgr8.v1"),), checks=(DependencyCheck("model", "object_detector"),)
    ),
    communication=Communication(provides="object-tracks.v1", emits={"object_alert": OBJECT_ARGS}),
    lifecycle=Lifecycle(invariants=CAMERA_INVARIANTS),
    timeouts=Timeouts(ready_s=8),
)
