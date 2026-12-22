"""Associate nearby detections conservatively. Publish immutable scenes to readers."""

from dataclasses import dataclass
from itertools import count
from math import hypot, inf

TRACK_RETENTION_S = 1.0


@dataclass(frozen=True)
class Box:
    label: str
    x: float
    y: float
    width: float
    height: float
    confidence: float = 1.0

    def overlap(self, other):
        if self.label != other.label or hypot(self.x - other.x, self.y - other.y) > .15:
            return 0.
        dx = min(self.x + self.width / 2, other.x + other.width / 2) - max(
            self.x - self.width / 2, other.x - other.width / 2)
        dy = min(self.y + self.height / 2, other.y + other.height / 2) - max(
            self.y - self.height / 2, other.y - other.height / 2)
        intersection = max(0., dx) * max(0., dy)
        if intersection == 0:
            return 0.
        return intersection / (self.width * self.height + other.width * other.height - intersection)


def clear_match(scores):
    """Accept the strongest overlap only when it clearly exceeds the runner-up."""
    ranked = sorted(scores, reverse=True)
    if ranked and (len(ranked) == 1 or ranked[0][0] > 1.5 * ranked[1][0]):
        return ranked[0][1]
    return None


@dataclass(frozen=True)
class Track:
    id: int
    box: Box
    seen: float


@dataclass(frozen=True)
class Candidate:
    label: str
    logit: float
    winner: str
    winning_logit: float
    cutoff_logit: float


@dataclass(frozen=True)
class Scene:
    timestamp: float = -inf
    aspect: float = 1
    tracks: tuple[Track, ...] = ()
    candidates: tuple[Candidate, ...] | None = None

    def target(self, track):
        return {"x": track.box.x, "y": track.box.y, "aspect": self.aspect}

class ObjectTracks:
    def __init__(self, *, moving_camera=False):
        self.moving_camera = moving_camera
        self.ids = count(1)
        self.clear()

    def clear(self):
        self.scene = Scene()

    def update(self, timestamp, aspect, boxes, candidates=None):
        previous = [track for track in self.scene.tracks
                    if timestamp - track.seen <= TRACK_RETENTION_S and aspect == self.scene.aspect]
        by_track = {track.id: [] for track in previous}
        by_box = [[] for _ in boxes]
        for index, box in enumerate(boxes):
            for track in previous:
                score = box.overlap(track.box)
                # A small wrist step can move a narrow box completely off its old pixels.
                # Keep this fallback below real overlap and require mutual agreement.
                if (self.moving_camera and score < .12 and track.box.label == box.label
                        and track.seen == self.scene.timestamp and timestamp - track.seen <= .5
                        and hypot(box.x - track.box.x, box.y - track.box.y) <= .10):
                    score = .12
                if score >= .12:
                    by_track[track.id].append((score, index))
                    by_box[index].append((score, track.id))

        # Keep unmatched tracks through a brief occlusion. Competing matches
        # must agree in both directions or the old identity is retired.
        tracks = [track for track in previous if not by_track[track.id]]
        for index, box in enumerate(boxes):
            identity = clear_match(by_box[index])
            if identity is None or clear_match(by_track[identity]) != index:
                identity = next(self.ids)
            tracks.append(Track(identity, box, timestamp))
        self.scene = Scene(timestamp, aspect, tuple(tracks), candidates)
