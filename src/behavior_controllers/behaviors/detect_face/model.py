"""Use face landmarks for frontal greetings, retaining side views as presence."""

from pathlib import Path

import cv2

YUNET_MODEL = Path("assets/models/face_detection_yunet_2023mar.onnx")


def _frontal(face):
    # Project the nose onto the eye line so head tilt doesn't count as turning away.
    right, left, nose = face[4:6], face[6:8], face[8:10]
    axis = left - right
    distance_sq = axis @ axis
    return distance_sq > 0 and .15 <= (nose - right) @ axis / distance_sq <= .85


class FaceClassifier:
    def __init__(self):
        if not YUNET_MODEL.is_file():
            raise FileNotFoundError(f"Face detection requires {YUNET_MODEL}. See docs/getting-started.md for setup.")
        self.detector = cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", (640, 480), score_threshold=.75)

    def classify(self, frame):
        height, width = frame.shape[:2]
        scale = min(1, 640 / max(width, height))
        w, h = max(1, round(width * scale)), max(1, round(height * scale))
        if scale < 1:
            frame = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(frame)
        if faces is None or not len(faces):
            return (), False
        targets = tuple(
            ((face[0] + face[2] / 2) / w, (face[1] + face[3] / 2) / h, width / height)
            for face in faces if face[14] >= .85 and _frontal(face)
        )
        # A turned face still counts as present, but cannot trigger a greeting.
        return targets, True
