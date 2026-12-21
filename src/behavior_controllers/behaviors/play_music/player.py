"""Bounded audio delivery on the serialized controller thread."""

import numpy as np

from ...schema.lifecycle import BehaviorFailure


class StreamPlayer:
    """Keep samples until the adapter counts them as rendered, including across loans."""

    def __init__(self, worker, rate, clock, stall_s):
        self.worker = worker
        self.target = max(1, rate // 2)
        self.clock = clock
        self.stall_s = stall_s
        self.eof = False
        self.buffer = np.empty(0, np.float32)

    def open(self):
        # Device counters and the stall timer start over with each new handle.
        self.sent = self.rendered = 0
        self.sealed = False
        self.progress = self.clock()

    def _consume(self, state):
        count = state["rendered_frames"] - self.rendered
        if not 0 <= count <= self.sent:
            raise BehaviorFailure("playback_stopped", "Invalid speaker frame counter")
        if count:
            self.buffer = self.buffer[count:]
            self.sent -= count
            self.rendered += count
            self.progress = self.clock()
        return count

    def checkpoint(self, state):
        # Cancellation discards queued audio. Only the final rendered count
        # distinguishes discarded frames from those played since the last poll.
        if state["status"] not in ("cancelled", "completed"):
            raise BehaviorFailure("playback_stopped", "Speaker stop unconfirmed")
        self._consume(state)

    def poll(self, operation):
        state = operation.poll()
        if state["status"] == "completed" and self.sealed:
            return "finished"
        if state["status"] != "running":
            raise BehaviorFailure("playback_stopped")
        advanced = self._consume(state)
        if self.clock() - self.progress >= self.stall_s:
            raise BehaviorFailure("music_stalled")

        # For streamed tracks retain at most the target plus one decoder chunk.
        room = min(state["available_frames"], self.target - self.sent)
        if not self.sealed and room > 0:
            if self.sent == len(self.buffer) and not self.eof:
                message = self.worker.read()
                if message is not None:
                    kind, samples = message
                    if kind == "end":
                        self.eof = True
                    else:
                        self.buffer = np.concatenate((self.buffer, samples))
            chunk = self.buffer[self.sent:self.sent + room]
            if len(chunk):
                operation.append(chunk)
                self.sent += len(chunk)
            if self.eof and self.sent == len(self.buffer):
                operation.finish()
                self.sealed = True

        playing = self.rendered and (state["queued_frames"] or advanced or self.sealed)
        return "playing" if playing else "buffering"
