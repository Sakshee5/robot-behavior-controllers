from collections import deque

from ..helpers.camera_worker import CameraWorker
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
        entry = rt.plan.entries.get("follow_object")
        busy = entry and any(rt.resources.foreground_busy(key)
                             for key, access in entry.bindings["look_at"].claims.items()
                             if access == "write")
        available = follow is None and not rt.events.pending("face_alert") and not busy
        label = self.encounters.observe(scene, available=available,
                                        following=follow.arguments["object"] if follow else None)
        if label:
            ctx.emit("object_alert", {"object": label}, observed_at=scene.timestamp)
