"""Bounded audio delivery on the serialized controller thread."""

import numpy as np

from ...schema.lifecycle import BehaviorFailure


def demo_samples(rate):
    """An original, quiet 16-second phrase with soft attacks and releases."""
    t = np.arange(max(1, rate // 2), dtype=np.float32) / rate
    envelope = .09 * np.minimum(t * 50, 1) * np.exp(-6 * t) * np.minimum((.5 - t) * 40, 1)
    notes = (0, 4, 7, 11, 9, 7, 4, 2, -3, 0, 4, 7, 5, 4, 2, 0)
    phrase = []
    for semitones in notes:
        phase = 2 * np.pi * 261.63 * 2 ** (semitones / 12) * t
        phrase.append(envelope * (np.sin(phase) + .22 * np.sin(2 * phase)))
    return np.tile(np.concatenate(phrase), 2).astype(np.float32)


class StreamPlayer:
    def __init__(self, operation, worker, rate, clock, stall_s):
        self.stall_s = stall_s
        self.operation = operation
        self.worker = worker
        self.clock = clock
        self.target = max(1, rate // 2)
        self.pending = None
        self.sealed = False
        self.rendered = 0
        self.progress = clock()

    def poll(self):
        state = self.operation.poll()
        if state["status"] == "completed" and self.sealed:
            return "finished"
        if state["status"] != "running":
            raise BehaviorFailure("playback_stopped")
        advanced = state["rendered_frames"] > self.rendered
        if advanced:
            self.rendered = state["rendered_frames"]
            self.progress = self.clock()
        elif self.clock() - self.progress >= self.stall_s:
            raise BehaviorFailure("music_stalled")

        # One bounded write per tick. The device only consumes data between polls.
        queued = state["queued_frames"]
        room = min(state["available_frames"], self.target - queued)
        if not self.sealed and room > 0:
            if self.pending is None:
                message = self.worker.read()
                if message is not None:
                    kind, self.pending = message
                    if kind == "end":
                        self.operation.finish()
                        self.sealed = True
            if self.pending is not None:
                self.operation.append(self.pending[:room])
                self.pending = self.pending[room:] if len(self.pending) > room else None

        return "playing" if self.rendered and (queued or advanced or self.sealed) else "buffering"
