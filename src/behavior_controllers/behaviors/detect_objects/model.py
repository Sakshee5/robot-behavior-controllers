"""Local YOLO26 detections from the timestamped camera stream."""

import ctypes
import logging
import os
import sys
from importlib.metadata import PackageNotFoundError, distribution
from time import monotonic

import cv2
import numpy as np

from ...schema.objects import TRACKABLE
from .tracks import Box, Candidate

# Zero-based YOLO class indices. The shared object vocabulary calls COCO's cup class "mug".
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
PHONE_CLASS = COCO_LABELS.index("cell phone")
logger = logging.getLogger(__name__)


def _percent(logit):
    return f"{100 * np.exp(-np.logaddexp(0., -float(logit))):.3g}%"


def _candidates(logits, winners, scores, accepted, cutoff):
    """Keep one score per target, including targets that missed the cutoff."""
    if not len(winners):
        return ()
    best = logits.argmax(axis=0)
    # Prefer an accepted box when a higher-scoring proposal lost to another class.
    candidates = []
    for label, name in enumerate(COCO_LABELS):
        if name in TRACKABLE:
            i = accepted.get(label, best[label])
            candidates.append(Candidate(name, float(logits[i, label]), COCO_LABELS[winners[i]], float(scores[i]), cutoff))
    return tuple(candidates)


def confidence_summary(candidates, label):
    if candidates is None:
        return "confidence unavailable"
    candidate = next((c for c in candidates if c.label == label), None)
    if candidate is None:
        return "no boxes proposed"
    parts = [f"confidence {_percent(candidate.logit)}", f"cutoff {_percent(candidate.cutoff_logit)}"]
    if candidate.logit < candidate.cutoff_logit:
        parts.append("below cutoff")
    if candidate.winner != label:
        parts.append(f"higher score on same box: {candidate.winner} {_percent(candidate.winning_logit)}")
    return " | ".join(parts)


def _debug_summary(logits, winners, scores, tracked_count, cutoff):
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
        accepted = name in TRACKABLE and score >= cutoff
        if rank < 5 or accepted:
            status = "accepted" if accepted else "below cutoff" if name in TRACKABLE else "unsupported"
            candidates.append(f"{name} {_percent(score)} ({status})")

    # Check every box for the phone, including boxes won by a different label.
    i = logits[:, PHONE_CLASS].argmax()
    phone = f"best cell phone {_percent(logits[i, PHONE_CLASS])}"
    if winners[i] != PHONE_CLASS:
        phone += f" (same box won by {COCO_LABELS[winners[i]]} {_percent(scores[i])})"
    return f"{tracked_count} boxes accepted at {_percent(cutoff)} cutoff | {', '.join(candidates)} | {phone}"


def _cuda_session(ort, path, options):
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        return None
    try:
        cudnn = distribution("nvidia-cudnn-cu12")
    except PackageNotFoundError:
        return None
    try:
        ort.preload_dlls(directory="")
        if sys.platform == "win32":
            # ORT 1.23's preload list predates these cuDNN components.
            for name in ("cudnn_engines_tensor_ir64_9.dll", "cudnn_ext64_9.dll", "cudnn_cnn64_9.dll"):
                dll = cudnn.locate_file("nvidia/cudnn/bin") / name
                if dll.is_file():
                    ctypes.CDLL(str(dll))
        cuda = ("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC"})
        session = ort.InferenceSession(str(path), options, providers=[cuda, "CPUExecutionProvider"])
        if "CUDAExecutionProvider" not in session.get_providers():
            logger.warning("CUDA unavailable for %s. Using CPU.", path)
            return None
        # Some DLLs load only on first convolution. Avoid silently running XL on CPU.
        session.disable_fallback()
        session.run(["logits", "pred_boxes"], {"pixel_values": np.zeros((1, 3, 640, 640), np.float32)})
        return session
    except Exception as exc:
        logger.warning("CUDA startup failed for %s. Using CPU. %s", path, exc)
        return None


def _letterbox(frame):
    h, w = frame.shape[:2]
    scale = 640 / max(w, h)
    width, height = max(1, round(w * scale)), max(1, round(h * scale))
    left, top = (640 - width) // 2, (640 - height) // 2
    canvas = np.full((640, 640, 3), 114, np.uint8)
    canvas[top:top + height, left:left + width] = cv2.resize(frame, (width, height))
    return cv2.dnn.blobFromImage(canvas, 1 / 255, swapRB=True), (left, top, width, height)


class Yolo26:
    """Read the ONNX Community export with normalized center boxes and COCO logits."""

    def __init__(self, path, *, cpu_fallback=None, wrist=False):
        import onnxruntime as ort

        options = ort.SessionOptions()
        self.cutoff = np.log(.30 / .70) if wrist else np.log(.35 / .65)
        options.intra_op_num_threads = min(6, max(1, (os.cpu_count() or 2) // 2)) if wrist else 2
        self.session = _cuda_session(ort, path, options)
        if self.session is None:
            path = cpu_fallback or path
            self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        logger.info("Object detector %s using %s", path, self.session.get_providers()[0])
        self.next_debug_at = 0.
        self.last_candidates = None

    def detect(self, frame):
        blob, (left, top, w, h) = _letterbox(frame)
        logits, boxes = self.session.run(["logits", "pred_boxes"], {"pixel_values": blob})
        logits = logits[0]
        labels = logits.argmax(axis=1)
        scores = logits[np.arange(len(labels)), labels]
        detections = []
        accepted = {}
        for i, label in enumerate(labels):
            if COCO_LABELS[label] in TRACKABLE and scores[i] >= self.cutoff:
                x, y, width, height = boxes[0, i] * 640
                x1, x2 = np.clip(((x - left - width / 2) / w, (x - left + width / 2) / w), 0, 1)
                y1, y2 = np.clip(((y - top - height / 2) / h, (y - top + height / 2) / h), 0, 1)
                if x2 <= x1 or y2 <= y1:
                    continue
                box = Box(COCO_LABELS[label], float((x1 + x2) / 2), float((y1 + y2) / 2),
                          float(x2 - x1), float(y2 - y1), float(1 / (1 + np.exp(-scores[i]))))
                if label not in accepted or scores[i] > scores[accepted[label]]:
                    accepted[label] = i
                detections.append(box)
        self.last_candidates = _candidates(logits, labels, scores, accepted, self.cutoff)
        if logger.isEnabledFor(logging.DEBUG):
            now = monotonic()
            if now >= self.next_debug_at:
                logger.debug("YOLO: %s", _debug_summary(logits, labels, scores, len(detections), self.cutoff))
                self.next_debug_at = now + 1.
        return detections
