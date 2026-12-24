"""Convert ordered adapter samples to PCM on a continuous sample clock."""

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


def playback_room(state, rate):
    """Limit queued playback to half a second and respect smaller device buffers."""
    target = max(1, rate // 2)
    return max(0, min(state.get("available_frames", target), target - state.get("queued_frames", 0)))


class VoiceAudio:
    sample_rate = 24000

    def __init__(self, microphone_rate, speaker_rate, *, enabled=True):
        self.input = deque(maxlen=25)
        self.output = deque()
        self.lock = Lock()
        self.speaker_rate = speaker_rate
        self.to_pcm = Resampler(microphone_rate, self.sample_rate)
        self.set_playback(enabled)

    def set_playback(self, enabled):
        with self.lock:
            self.output.clear()
            self.queued = 0
            self.enabled = enabled
            self.to_speaker = Resampler(self.sample_rate, self.speaker_rate)

    def receive(self, blocks):
        for block in blocks:
            samples = self.to_pcm.convert(block)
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
            raise ValueError("Incomplete PCM16 output")
        with self.lock:
            if not self.enabled:
                return
            samples = self.to_speaker.convert(np.frombuffer(pcm, dtype="<i2"))
            if self.queued + len(samples) > self.speaker_rate * 60:
                raise BufferError("Voice output backlog")
            self.queued += len(samples)
            if len(samples):
                self.output.append(samples.astype(np.float32) / 32768)

    def take_output(self, limit=None):
        chunks = []
        with self.lock:
            room = self.queued if limit is None else limit
            while self.output and room > 0:
                samples = self.output.popleft()
                if len(samples) > room:
                    self.output.appendleft(samples[room:])
                    samples = samples[:room]
                self.queued -= len(samples)
                room -= len(samples)
                chunks.append(samples)
        if chunks:
            return chunks[0] if len(chunks) == 1 else np.concatenate(chunks)
