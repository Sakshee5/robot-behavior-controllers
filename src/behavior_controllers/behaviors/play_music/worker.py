"""Isolate blocking DNS, HTTP and codec calls from the robot control loop."""

from multiprocessing import get_context
from queue import Empty

from ...schema.lifecycle import BehaviorFailure


class Worker:
    def __init__(self, target, *args):
        ctx = get_context("spawn")
        self.queue = ctx.Queue(maxsize=8)
        self.process = ctx.Process(target=target, args=(self.queue, *args), daemon=True)
        try:
            self.process.start()
        except Exception:
            self.queue.close()
            raise

    def read(self):
        try:
            message = self.queue.get_nowait()
        except Empty:
            if self.process.is_alive():
                return None
            # A final message may have arrived between the empty check and exit.
            try:
                message = self.queue.get_nowait()
            except Empty:
                raise BehaviorFailure("music_worker_stopped") from None
        if message[0] == "error":
            raise BehaviorFailure(message[1])
        return message

    def close(self):
        # A cancelled worker can be blocked in a network read or a full queue.
        # The queue is private to this invocation and is never read after Stop.
        if self.process.is_alive():
            self.process.terminate()
        self.process.join(timeout=1)
        if self.process.is_alive():
            self.process.kill()
            self.process.join(timeout=1)
        self.queue.close()
        self.process.close()
