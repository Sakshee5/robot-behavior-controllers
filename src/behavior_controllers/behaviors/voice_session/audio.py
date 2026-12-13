"""Convert ordered adapter samples to live PCM on a continuous sample clock."""

from collections import deque
from threading import Lock

import numpy as np


class Resampler:
    """Interpolate mono PCM on a continuous sample clock across network chunks."""

    def __init__(self, source_rate, target_rate):
        self.source_rate = source_rate
        self.target_rate = target_rate
        self.previous = None
        self.phase = 0

    def convert(self, samples):
        if self.previous is not None:
            samples = np.concatenate(([self.previous], samples))
        self.previous = samples[-1]
        limit = (len(samples) - 1) * self.target_rate
        positions = np.arange(self.phase, limit, self.source_rate)
        self.phase += len(positions) * self.source_rate - limit
        return np.interp(positions / self.target_rate, np.arange(len(samples)), samples)


class VoiceAudio:
    sample_rate = 24000

    def __init__(self, microphone_rate, speaker_rate, *, enabled=True):
        self.input = deque(maxlen=25)
        self.output = []
        self.lock = Lock()
        self.speaker_rate = speaker_rate
        self.to_live = Resampler(microphone_rate, self.sample_rate)
        self.set_playback(enabled)

    def set_playback(self, enabled):
        with self.lock:
            self.output.clear()
            self.queued = 0
            self.enabled = enabled
            self.to_speaker = Resampler(self.sample_rate, self.speaker_rate)

    def receive(self, blocks):
        for block in blocks:
            samples = self.to_live.convert(block)
            pcm = np.clip(samples * 32768, -32768, 32767).astype("<i2")
            with self.lock:
                self.input.append(pcm.tobytes())

    def take_input(self):
        with self.lock:
            data = b"".join(self.input)
            self.input.clear()
            return data

    def play(self, pcm):
        if not pcm or len(pcm) % 2:
            raise ValueError("Incomplete live PCM16 output")
        with self.lock:
            if not self.enabled:
                return
            samples = self.to_speaker.convert(np.frombuffer(pcm, dtype="<i2"))
            self.queued += len(samples)
            if self.queued > self.speaker_rate * 4:
                raise BufferError("Voice output backlog")
            if len(samples):
                self.output.append(samples.astype(np.float32) / 32768)

    def take_output(self):
        with self.lock:
            chunks, self.output = self.output, []
            self.queued = 0
        if chunks:
            return np.concatenate(chunks)
