from collections import deque

from ..helpers.camera_worker import CameraWorker
from .encounters import ObjectEncounters
from .tracks import ObjectTracks


class Detect(CameraWorker):
    def start(self):
        self.tracks = ObjectTracks(moving_camera=self.moving_camera)
        self.samples = deque(maxlen=16)
        self.last_observed = float("-inf")
        config = self.configuration
        self.encounters = ObjectEncounters(config["alert_objects"], config["alert_dwell_s"],
                                           config["alert_absence_s"])
        super().start()

    def model(self):
        if self.moving_camera:
            return self.ctx.model_factory(wrist=True)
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
        scene = self.output
        if not ctx.can_trigger_actions:
            self.samples.clear()
            return
        follow = ctx.active_arguments("follow_object")
        if scene.timestamp <= self.last_observed and follow is None:
            return
        since = self.alert_since()
        now = ctx.clock()
        fresh_s = self.configuration["alert_fresh_s"]
        # The camera can produce several scenes between ticks. An intermediate
        # second book must break dwell, but only the latest scene can start a run.
        while self.samples and self.samples[0].timestamp < scene.timestamp:
            sample = self.samples.popleft()
            if sample.timestamp > self.last_observed and 0 <= now - sample.timestamp <= fresh_s:
                self.encounters.observe(sample, available=False, since=since)
        if not 0 <= now - scene.timestamp <= fresh_s:
            return
        self.last_observed = scene.timestamp
        # The face producer polls first. Leave this encounter eligible on the
        # next fresh frame if a greeting is pending or foreground motion is busy.
        available = (follow is None and not ctx.event_pending("face_alert")
                     and not ctx.foreground_busy_for("follow_object"))
        label = self.encounters.observe(scene, available=available, since=since,
                                        following=follow["object"] if follow else None)
        if label:
            ctx.emit("object_alert", {"object": label}, observed_at=scene.timestamp)
