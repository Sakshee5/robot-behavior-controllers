"""Shared wire contracts. A provider's own schema IDs stay with its adapter."""

from copy import deepcopy

import numpy as np

from .validation import validate_payload

EMPTY = "empty.v1"
IMAGE_POINT = "image-point.v1"
IDLE_SHIFT = "idle-shift.v1"
LIGHT = "light.v1"
PLAYBACK = "playback.v1"
POSTURE = "posture.v1"
TIMESTAMPED_PNG = "timestamped-png.v1"
BGR8 = "bgr8.v1"
ALIGNED_RGBD = "aligned-rgbd.v1"
XYZ_METRES = "xyz-metres.v1"
MONO_F32 = "mono-f32.v1"
AUDIO_STREAM = "audio-stream.v1"


def _object(properties, *, optional=(), extra=False):
    return {
        "type": "object",
        "properties": properties,
        "required": [key for key in properties if key not in optional],
        "additionalProperties": extra,
    }


_UNIT = {"type": "number", "minimum": 0, "maximum": 1}
_ASPECT = {"type": "number", "exclusiveMinimum": 0}
_SAMPLE = {"type": "number", "minimum": -1, "maximum": 1}
_INPUTS = {
    EMPTY: _object({}),
    IMAGE_POINT: _object({"x": _UNIT, "y": _UNIT, "aspect": _ASPECT}),
    IDLE_SHIFT: _object(
        {"duration_s": {"type": "number", "minimum": 1, "maximum": 30}},
        optional=("duration_s",),
    ),
    MONO_F32: _object({"samples": {"type": "array", "items": _SAMPLE, "minItems": 1}}),
}
INPUT_IDS = frozenset(_INPUTS)
_POSTURE = _object({"is_neutral": {"type": "boolean"}})
_PNG = {
    "mime_type": {"const": "image/png"},
    "data_base64": {"type": "string", "minLength": 1},
    "aspect": _ASPECT,
}
_DRAIN = _object(
    {
        key: {"type": "integer", "minimum": 0}
        for key in ("queued_frames", "rendered_frames", "available_frames")
    },
    extra=True,
)


def parameters(operation):
    """Resolve an operation's argument schema without exposing mutable shared definitions."""
    schema_id = operation["input"]
    schema = (
        _INPUTS[schema_id] if schema_id in INPUT_IDS else operation.get("parameters")
    )
    return deepcopy(schema)


def playback_result(action=None):
    """A native action receipt can also carry timing or phase details."""
    return _object(
        {
            "action": {"const": action}
            if action
            else {"type": "string", "minLength": 1},
            "duration_s": {"type": "number", "minimum": 0},
        },
        extra=True,
    )


def png_result(*, timestamped):
    """Capture consumes the timestamp when checking freshness."""
    fields = deepcopy(_PNG)
    if timestamped:
        fields["timestamp"] = {"type": "number"}
    return _object(fields, extra=True)


_RESULTS = {
    EMPTY: _INPUTS[EMPTY],
    PLAYBACK: playback_result(),
    TIMESTAMPED_PNG: png_result(timestamped=True),
}


def audio_metadata(*, ordered=False, drainable=False, max_rate=None):
    """Specify the capabilities required by an audio consumer."""
    rate = {"type": "integer", "minimum": 1}
    if max_rate is not None:
        rate["maximum"] = max_rate
    fields = {"sample_rate": rate}
    if ordered:
        fields["ordered"] = {"const": True}
    if drainable:
        fields["drainable"] = {"const": True}
    return _object(fields, extra=True)


def posture(is_neutral):
    return {"is_neutral": is_neutral}


def _array(value, dtype, ndim):
    if (
        not isinstance(value, np.ndarray)
        or value.dtype != dtype
        or value.ndim != ndim
        or not value.size
    ):
        raise ValueError(f"Expected a nonempty {ndim}D {np.dtype(dtype)} array")


def validate_samples(samples):
    """Check binary audio directly without converting a clip to Python objects."""
    _array(samples, np.float32, 1)
    if not (
        _SAMPLE["minimum"] <= samples.min() and samples.max() <= _SAMPLE["maximum"]
    ):
        raise ValueError("Expected mono samples between -1 and 1")


def validate_arguments(schema_id, arguments):
    """Check built-in operation inputs before dispatch. SDK extensions validate their own payloads."""
    if schema_id == MONO_F32 and isinstance(arguments.get("samples"), np.ndarray):
        if arguments.keys() != {"samples"}:
            raise ValueError("Expected only samples")
        validate_samples(arguments["samples"])
    elif schema_id in _INPUTS:
        validate_payload(_INPUTS[schema_id], arguments)


def validate_state(operation, state):
    """Validate terminal results and drainable audio progress."""
    if state["status"] not in ("running", "completed", "cancelled", "failed"):
        raise ValueError("Invalid operation status")
    if "committed" in state and (type(state["committed"]) is not bool
                                  or state["committed"] and state["status"] != "running"):
        raise ValueError("Only running operations can be committed")
    output = operation["output"]
    if state["status"] == "completed" and output in _RESULTS:
        validate_payload(_RESULTS[output], state.get("result"))
    if (
        output == AUDIO_STREAM
        and operation.get("drainable")
        and state["status"] in ("running", "completed", "cancelled")
    ):
        validate_payload(_DRAIN, state)


def validate_stream(schema_id, payload):
    """Validate stream shapes without copying images or scanning every pixel."""
    if schema_id == POSTURE:
        validate_payload(_POSTURE, payload)
    elif schema_id == MONO_F32:
        validate_samples(payload)
    elif schema_id in (BGR8, XYZ_METRES):
        _array(payload, np.uint8 if schema_id == BGR8 else np.float32, 3)
        if payload.shape[-1] != 3:
            raise ValueError("Expected three channels")
    elif schema_id == ALIGNED_RGBD:
        if not isinstance(payload, tuple) or len(payload) != 2:
            raise ValueError("Expected a color and depth pair")
        color, depth = payload
        validate_stream(BGR8, color)
        _array(depth, np.float32, 2)
        if depth.shape != color.shape[:2]:
            raise ValueError("Depth and color dimensions must match")
