"""One pipe carries music commands and status between the controller and worker."""

from multiprocessing import get_context
from time import monotonic

from ....runtime.handler import BehaviorHandler
from ....schema.lifecycle import BehaviorFailure
from . import provider


class Worker:
    def __init__(self, target, *args):
        ctx = get_context("spawn")
        self.started = False
        self.terminal = None
        self.channel, child = ctx.Pipe()
        self.process = ctx.Process(target=target, args=(child, *args), daemon=True)
        try:
            self.process.start()
        except Exception:
            self.channel.close()
            raise
        finally:
            child.close()

    def read(self, timeout=0):
        try:
            if not self.terminal and not self.channel.poll(timeout):
                return None
            message = self.terminal or self.channel.recv()
            if message[0] == "request_start":
                # Only the controller can grant playback. Before this point
                # cancellation is safe even with a lookup or request pending.
                self.channel.send("start")
                self.started = True
                return None
        except (EOFError, OSError):
            raise BehaviorFailure("music_worker_stopped") from None

        kind, value = message
        # A loan may observe completion before the handler's next poll.
        if kind in ("error", "end", "results", "unsafe"):
            self.terminal = message
        if kind == "unsafe":
            raise BehaviorFailure("relinquish_failed", "Could not confirm music stopped.")
        if kind == "error":
            raise BehaviorFailure(value, provider.FAILURES.get(value))
        return message

    def _send(self, command):
        if not self.terminal:
            try:
                self.channel.send(command)
            except (EOFError, OSError):
                # A track can end between ticks. Read its final report from the pipe.
                pass

    def _halt(self, command, timeout):
        self._send(command)
        deadline = monotonic() + timeout
        while True:
            message = self.read(max(0, deadline - monotonic()))
            if message is None:
                raise BehaviorFailure("music_worker_stopped", f"Music player did not acknowledge {command}.")
            if self.terminal or (command == "pause" and message[0] == "paused"):
                return

    def pause(self):
        if self.started:
            self._halt("pause", 3)

    def resume(self):
        if self.started:
            self._send("resume")

    def close(self):
        try:
            if self.started:
                self._halt("stop", 5)
        except BehaviorFailure:
            # An ordinary provider error is sent only after playback has ended.
            if not self.terminal or self.terminal[0] != "error":
                raise
        finally:
            if self.process.is_alive():
                self.process.terminate()
            self.process.join(timeout=1)
            if self.process.is_alive():
                self.process.kill()
                self.process.join(timeout=1)
            self.channel.close()
            self.process.close()


class MusicHandler(BehaviorHandler):
    worker = None

    def start_worker(self, target, *args):
        self.worker = Worker(target, *args)

    def close(self):
        if self.worker:
            self.worker.close()
            self.worker = None
