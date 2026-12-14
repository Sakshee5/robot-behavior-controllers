"""Frontal attention with profile-aware rearming using bundled OpenCV cascades."""

from pathlib import Path

import cv2

from ..helpers.encounter import Encounter as Encounter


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
