"""Render a plain-text announcement off the controller thread, without a cloud call."""

import io
import shutil
import subprocess
import wave

import numpy as np


def render(text, rate):
    engine = shutil.which("espeak-ng")
    if not engine:
        raise RuntimeError("Install espeak-ng for local delivery")
    # Plain UTF-8 stdin. Never enable SSML or interpolate a message into a command.
    audio = subprocess.run([engine, "-b", "1", "--stdin", "--stdout"], input=text.encode("utf-8"),
                           capture_output=True, check=True, timeout=8).stdout
    with wave.open(io.BytesIO(audio)) as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError("Unsupported speech format")
        hz = wav.getframerate()
        samples = np.frombuffer(wav.readframes(60 * hz + 1), "<i2")
    if not 0 < len(samples) <= 60 * hz:
        raise ValueError("Empty or excessively long announcement")
    output = np.interp(np.arange(0, len(samples), hz / rate), np.arange(len(samples)), samples)
    return (output / 32768).astype(np.float32)
