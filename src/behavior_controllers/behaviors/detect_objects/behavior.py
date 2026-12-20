"""Timestamped scene producer. A scene with no matches is healthy."""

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
from ...schema.dependencies import Dependencies, DependencyCheck, stream
from ..helpers.camera_worker import CAMERA_FAILURES, CAMERA_INVARIANTS
from ..helpers.object_target import OBJECT_ARGS, TRACKS
from .handler import Detect

SPEC = launch_service(
    name="detect_objects",
    description="Track objects across camera frames for pointing and following. "
    "Signal sustained sightings of configured targets for automatic following.",
    handler=Detect,
    interface=Interface(failures=CAMERA_FAILURES),
    configuration=settings(
        interval_s=seconds(0.06),
        max_scene_age_s=seconds(2.0),
        alert_objects={
            "type": "array",
            "uniqueItems": True,
            "items": OBJECT_ARGS["properties"]["object"],
            "default": ["book"],
        },
        alert_dwell_s=seconds(0.75),
        alert_absence_s=seconds(3.0),
        alert_fresh_s=seconds(0.5),
    ),
    dependencies=Dependencies(
        streams=(stream("camera.rgb", schemas.BGR8),), checks=(DependencyCheck("model", "object_detector"),)
    ),
    communication=Communication(provides=TRACKS.output, emits={"object_alert": OBJECT_ARGS}),
    lifecycle=Lifecycle(invariants=CAMERA_INVARIANTS),
    timeouts=Timeouts(ready_s=30),
)
