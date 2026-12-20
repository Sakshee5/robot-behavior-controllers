"""Local protocol: one JSON line followed by bounded, contiguous NumPy buffers."""
import json
from math import prod

import numpy as np

PROTOCOL = 1
MAX_BYTES = 32 * 1024 * 1024
MAX_HEADER = 16384
# Responses may include a base64-encoded 640 x 480 PNG. Requests stay small.
MAX_REPLY = 2 * 1024 * 1024


def supports_protocol(version):
    """Require an integer version even when JSON booleans compare equal to it."""
    return type(version) is int and version == PROTOCOL


def _buffer_size(dtype, shape):
    if (dtype not in ("|u1", "<f4") or not 1 <= len(shape) <= 3
            or not all(type(n) is int and n > 0 for n in shape)):
        raise ValueError("Invalid hardware buffer")
    return prod(shape) * np.dtype(dtype).itemsize


def send(file, message, arrays=(), *, limit=MAX_HEADER):
    specs = [(a.dtype.str, a.shape) for a in arrays]
    if sum(_buffer_size(*spec) for spec in specs) > MAX_BYTES:
        raise ValueError("Hardware message too large")
    header = dict(message, buffers=specs)
    line = json.dumps(header, allow_nan=False).encode() + b"\n"
    if len(line) > limit:
        raise ValueError("Hardware header too large")
    file.write(line)
    for array in arrays:
        file.write(memoryview(np.ascontiguousarray(array)).cast("B"))
    file.flush()


def receive(file, *, limit=MAX_HEADER):
    line = file.readline(limit)
    if not line:
        raise EOFError("Hardware connection closed")
    if not line.endswith(b"\n"):
        raise ValueError("Invalid hardware header")
    header = json.loads(line)
    if not isinstance(header, dict) or not isinstance(header.get("buffers"), list):
        raise TypeError("Invalid hardware message")
    arrays = []
    remaining = MAX_BYTES
    for dtype, shape in header.pop("buffers"):
        size = _buffer_size(dtype, shape)
        remaining -= size
        if remaining < 0:
            raise ValueError("Hardware message too large")
        data = file.read(size)
        if len(data) != size:
            raise EOFError("Incomplete hardware buffer")
        arrays.append(np.frombuffer(data, dtype=dtype).reshape(shape))
    return header, arrays
