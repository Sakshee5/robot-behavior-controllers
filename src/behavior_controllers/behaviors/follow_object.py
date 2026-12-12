from math import hypot

from .schema.contract import Behavior, Check, Failure, Handler, TRACK_RETENTION_S


class Follow(Handler):
    def prepare(self, arguments):
        label = arguments.get("object")
        side = arguments.get("side")
        track_id = arguments.get("track_id")
        if (not isinstance(label, str) or not label.strip() or side not in (None, "left", "right")
                or arguments.keys() - {"object", "side", "track_id"}
                or track_id is not None and (side or type(track_id) is not int or track_id < 1)):
            raise ValueError("Expected object and optionally side or positive track_id")
        scene = self.ctx.output("detect_objects")
        if not 0 <= self.ctx.clock() - scene.timestamp <= self.rules["fresh_s"]:
            raise Failure("stale_detections")
        matches = [t for t in scene.tracks if t.seen == scene.timestamp and t.box.label == label
                   and (track_id is None or t.id == track_id)]
        if not matches:
            raise Failure("target_unavailable")
        if len(matches) > 1:
            matches.sort(key=lambda t: t.box.x, reverse=side == "right")
            if not side or abs(matches[0].box.x - matches[1].box.x) <= self.rules["ambiguity_dx"]:
                raise Failure("ambiguous_target")
        self.point = scene.target(matches[0])
        self.track_id = matches[0].id
        return self.track_id

    def start(self):
        self.lent = False
        self.steer(self.point)

    def steer(self, point):
        self.close()
        self.operation = self.ctx.start("aim_light_at", point)
        self.point = point

    def lend(self, enabled):
        if enabled:
            self.close()
        self.lent = enabled

    def poll(self):
        scene = self.ctx.output("detect_objects")
        track = next((t for t in scene.tracks if t.id == self.track_id), None)
        now = self.ctx.clock()
        if not track or now - track.seen > self.rules["lost_s"]:
            raise Failure("target_lost")
        if self.lent:
            return
        if track.seen != scene.timestamp or now - track.seen > self.rules["fresh_s"]:
            if self.operation is not None:
                self.close()
                self.ctx.event("hold")
            return
        point = scene.target(track)
        if self.operation is None:
            self.ctx.event("resume")
            self.steer(point)
        else:
            self.ctx.finished(self.operation)
            if hypot(point["x"]-self.point["x"], point["y"]-self.point["y"]) >= self.rules["deadband"]:
                self.steer(point)


SPEC = Behavior("follow_object", Follow, (
    Check("ready", "detect_objects", "object-tracks.v1"),
    Check("streams", "camera.rgb", "bgr8.v1", access="read"),
    Check("operations", "aim_light_at", "playback.v1", "image-point.v1", "write"),
), "ongoing", arguments={"object": "required string", "side": "left|right", "track_id": "positive int"},
    rules={"fresh_s": .5, "lost_s": TRACK_RETENTION_S, "deadband": .015, "ambiguity_dx": .02},
    lends=("acknowledge",), reuse=True)
