"""Frontal attention with profile-aware rearming using bundled OpenCV cascades."""

from pathlib import Path

import cv2


class Encounter:
    dwell_s = 0.5
    absence_s = 3.0
    max_sample_gap_s = 1.0

    def __init__(self):
        self.last_sample = None
        self.frontal_since = None
        self.absent_since = None
        self.latched = False

    def observe(self, timestamp, frontal, present):
        if self.last_sample is not None:
            if timestamp <= self.last_sample:
                return False
            if timestamp - self.last_sample > self.max_sample_gap_s:
                # Missing camera time is evidence of neither attention nor departure.
                self.frontal_since = self.absent_since = None
        self.last_sample = timestamp
        if frontal or present:
            self.absent_since = None
        elif self.absent_since is None:
            self.absent_since = timestamp
        elif timestamp - self.absent_since >= self.absence_s:
            self.latched = False
        if not frontal:
            self.frontal_since = None
            return False
        if self.frontal_since is None:
            self.frontal_since = timestamp
        if self.latched or timestamp - self.frontal_since < self.dwell_s:
            return False
        self.latched = True
        return True


class FaceClassifier:
    def __init__(self):
        def load(name):
            path = Path(cv2.data.haarcascades) / f"haarcascade_{name}.xml"
            cascade = cv2.CascadeClassifier(str(path))
            if cascade.empty():
                raise RuntimeError(f"Could not load OpenCV face cascade: {path}")
            return cascade

        self.frontal = load("frontalface_default")
        self.profile = load("profileface")

    @staticmethod
    def _gray(frame):
        height, width = frame.shape[:2]
        scale = min(1, 320 / max(width, height))
        small = cv2.resize(frame, (max(1, round(width * scale)), max(1, round(height * scale))),
                           interpolation=cv2.INTER_AREA)
        return cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))

    def classify(self, frame, check_profile):
        gray = self._gray(frame)
        options = dict(scaleFactor=1.1, minNeighbors=5, minSize=(24, 24))
        aspect = frame.shape[1] / frame.shape[0]
        targets = tuple(((x + w / 2) / gray.shape[1], (y + h / 2) / gray.shape[0], aspect)
                        for x, y, w, h in self.frontal.detectMultiScale(gray, **options))
        present = bool(targets) or (check_profile and any(
            len(self.profile.detectMultiScale(view, **options)) for view in (gray, cv2.flip(gray, 1))
        ))
        return targets, present
