"""Pace faster-than-realtime audio and remove unheard speech from conversation history."""

from collections import deque
from queue import Queue
from threading import Event, Lock

import numpy as np


class Playback:
    def __init__(self, audio):
        self.audio = audio
        self.lock = Lock()
        self.interrupted = Event()
        self.truncations = Queue(maxsize=64)
        self.chunks = deque()
        self.frames = 0
        self.current = None
        self.sent = 0

    def append(self, event, pcm):
        with self.lock:
            if self.interrupted.is_set():
                return
            self.audio.play(pcm)
            samples = self.audio.take_output()
            if samples is not None:
                self.frames += len(samples)
                if self.frames > self.audio.speaker_rate * 60:
                    raise BufferError("Realtime speech backlog")
                self.chunks.append(((event["item_id"], event["content_index"]), samples))

    def interrupt(self):
        if self.audio.enabled:
            self.interrupted.set()

    def discard(self, operation):
        self.interrupted.set()
        queued = operation.poll().get("queued_frames", 0) if operation is not None else 0
        with self.lock:
            pending = dict.fromkeys((item for item, _ in self.chunks), 0)
            if self.current and (queued or self.current in pending):
                pending[self.current] = max(0, self.sent - queued)
            self.chunks.clear()
            self.frames = self.sent = 0
            self.current = None
        if operation is not None:
            operation.flush()
        for (item_id, index), heard in pending.items():
            self.truncations.put_nowait({
                "type": "conversation.item.truncate", "item_id": item_id, "content_index": index,
                "audio_end_ms": heard * 1000 // self.audio.speaker_rate,
            })
        self.interrupted.clear()

    def write(self, operation):
        # Only the controller thread may poll, flush or write the adapter.
        if self.interrupted.is_set():
            self.discard(operation)
            return
        if not self.chunks:
            return
        state = operation.poll()
        queued = state.get("queued_frames", 0)
        with self.lock:
            # Keep different items out of the device queue at the same time
            # so its queued frame count belongs to exactly one history item.
            item = self.chunks[0][0]
            if item != self.current:
                if queued:
                    return
                self.current = item
                self.sent = 0
            target = max(1, self.audio.speaker_rate // 2)
            room = min(state.get("available_frames", target), target - queued)
            if room <= 0:
                return
            batch = []
            while room and self.chunks and self.chunks[0][0] == item:
                _, samples = self.chunks.popleft()
                if len(samples) > room:
                    self.chunks.appendleft((item, samples[room:]))
                    samples = samples[:room]
                self.sent += len(samples)
                self.frames -= len(samples)
                room -= len(samples)
                batch.append(samples)
        operation.append(np.concatenate(batch) if len(batch) > 1 else batch[0])
