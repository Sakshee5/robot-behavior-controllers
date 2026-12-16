"""Timestamped scene producer. A scene with no matches is healthy."""

from collections import deque

from ...schema.behavior import launch_service
from ...schema.dependencies import DependencyCheck, stream
from ..helpers.camera_worker import CAMERA_INVARIANTS, CameraWorker
from ..helpers.object_target import OBJECT_ARGS
from .encounters import ObjectEncounters
from .tracks import ObjectTracks


class Detect(CameraWorker):
    def start(self):
        self.tracks = ObjectTracks()
        self.samples = deque(maxlen=16)
        self.last_observed = float("-inf")
        config = self.configuration
        self.encounters = ObjectEncounters(config["alert_objects"], config["alert_dwell_s"],
                                           config["alert_absence_s"])
        super().start()

    def model(self):
        return self.ctx.model_factory()

    def process(self, model, stamp, frame):
        h, w = frame.shape[:2]
        boxes = model.detect(frame)
        candidates = getattr(model, "last_candidates", None)
        self.tracks.update(stamp, w / h, boxes, candidates if isinstance(candidates, tuple) else None)
        self.samples.append(self.output)

    @property
    def output(self):
        return self.tracks.scene

    def poll(self):
        super().poll()
        ctx = self.ctx
        rt = ctx.runtime
        scene = self.output
        if not ctx.accepting_requests or rt.rest.mode != "awake":
            self.samples.clear()
            return
        follow = rt.by_name("follow_object")
        if scene.timestamp <= self.last_observed and follow is None:
            return
        now = ctx.clock()
        fresh_s = self.configuration["alert_fresh_s"]
        # The camera can produce several scenes between ticks. An intermediate
        # second book must break dwell, but only the latest scene can start a run.
        while self.samples and self.samples[0].timestamp < scene.timestamp:
            sample = self.samples.popleft()
            if sample.timestamp > self.last_observed and 0 <= now - sample.timestamp <= fresh_s:
                self.encounters.observe(sample, available=False)
        if not 0 <= now - scene.timestamp <= fresh_s:
            return
        self.last_observed = scene.timestamp
        # The face producer polls first. Leave this encounter eligible on the
        # next fresh frame if a greeting is pending or foreground motion is busy.
        available = (follow is None and not rt.events.pending("face_alert")
                     and not rt.resources.foreground_busy("lamp.motion"))
        label = self.encounters.observe(scene, available=available,
                                        following=follow.arguments["object"] if follow else None)
        if label:
            ctx.emit("object_alert", {"object": label}, observed_at=scene.timestamp)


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
