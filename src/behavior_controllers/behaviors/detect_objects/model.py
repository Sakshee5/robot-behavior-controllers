"""Local YOLO26 detections from the timestamped, fixed webcam stream."""

import logging
from time import monotonic

import cv2
import numpy as np

from .tracks import Box, Candidate

# Zero-based YOLO class indices. The lamp calls COCO's cup class "mug".
COCO_LABELS = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
    "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "mug", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard",
    "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase",
    "scissors", "teddy bear", "hair drier", "toothbrush",
)
TRACKABLE = frozenset({
    "bottle", "wine glass", "mug", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich",
    "orange", "potted plant", "laptop", "mouse", "remote", "keyboard", "cell phone", "book", "clock",
    "vase", "scissors",
})
PHONE_CLASS = COCO_LABELS.index("cell phone")
TRACKING_LOGIT = 0.0
logger = logging.getLogger(__name__)


def _percent(logit):
    return f"{100 * np.exp(-np.logaddexp(0., -float(logit))):.3g}%"


def _candidates(logits, winners, scores, accepted):
    """Keep one score per target, including targets that missed the cutoff."""
    if not len(winners):
        return ()
    best = logits.argmax(axis=0)
    # Prefer an accepted box when a higher-scoring proposal lost to another class.
    candidates = []
    for label, name in enumerate(COCO_LABELS):
        if name in TRACKABLE:
            i = accepted.get(label, best[label])
            candidates.append(Candidate(name, float(logits[i, label]), COCO_LABELS[winners[i]], float(scores[i])))
    return tuple(candidates)


def confidence_summary(candidates, label):
    if candidates is None:
        return "confidence unavailable"
    candidate = next((c for c in candidates if c.label == label), None)
    if candidate is None:
        return "no boxes proposed"
    parts = [f"confidence {_percent(candidate.logit)}", f"cutoff {_percent(TRACKING_LOGIT)}"]
    if candidate.logit < TRACKING_LOGIT:
        parts.append("below cutoff")
    if candidate.winner != label:
        parts.append(f"higher score on same box: {candidate.winner} {_percent(candidate.winning_logit)}")
    return " | ".join(parts)


def _debug_summary(logits, winners, scores, tracked_count):
    if not len(winners):
        return "no boxes proposed"
    # Collapse repeated proposals for the same label so they don't hide other objects.
    peaks = {}
    for label, score in zip(winners, scores):
        name = COCO_LABELS[label]
        if name not in peaks or score > peaks[name]:
            peaks[name] = score
    candidates = []
    for rank, (name, score) in enumerate(sorted(peaks.items(), key=lambda item: -item[1])):
        accepted = name in TRACKABLE and score >= TRACKING_LOGIT
        if rank < 5 or accepted:
            status = "accepted" if accepted else "below cutoff" if name in TRACKABLE else "unsupported"
            candidates.append(f"{name} {_percent(score)} ({status})")

    # Check every box for the phone, including boxes won by a different label.
    i = logits[:, PHONE_CLASS].argmax()
    phone = f"best cell phone {_percent(logits[i, PHONE_CLASS])}"
    if winners[i] != PHONE_CLASS:
        phone += f" (same box won by {COCO_LABELS[winners[i]]} {_percent(scores[i])})"
    return f"{tracked_count} boxes accepted at {_percent(TRACKING_LOGIT)} cutoff | {', '.join(candidates)} | {phone}"


class Yolo26:
    """Read the ONNX Community export with normalized center boxes and COCO logits."""

    def __init__(self, path):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        self.next_debug_at = 0.
        self.last_candidates = None

    def detect(self, frame):
        blob = cv2.dnn.blobFromImage(frame, 1 / 255, (640, 640), swapRB=True)
        logits, boxes = self.session.run(["logits", "pred_boxes"], {"pixel_values": blob})
        logits = logits[0]
        labels = logits.argmax(axis=1)
        scores = logits[np.arange(len(labels)), labels]
        detections = []
        accepted = {}
        for i, label in enumerate(labels):
            if COCO_LABELS[label] in TRACKABLE and scores[i] >= TRACKING_LOGIT:
                if label not in accepted or scores[i] > scores[accepted[label]]:
                    accepted[label] = i
                x, y, width, height = boxes[0, i]
                detections.append(Box(COCO_LABELS[label], float(np.clip(x, 0, 1)), float(np.clip(y, 0, 1)),
                                      float(width), float(height)))
        self.last_candidates = _candidates(logits, labels, scores, accepted)
        if logger.isEnabledFor(logging.DEBUG):
            now = monotonic()
            if now >= self.next_debug_at:
                logger.debug("YOLO: %s", _debug_summary(logits, labels, scores, len(detections)))
                self.next_debug_at = now + 1.
        return detections


# Keep existing imports working for callers that supply the nano weights.
Yolo26n = Yolo26
