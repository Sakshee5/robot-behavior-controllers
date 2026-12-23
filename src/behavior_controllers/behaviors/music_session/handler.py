from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass

from ...runtime.handler import BehaviorHandler
from ..helpers.music import spotify


@dataclass
class Controls:
    # Each playback publishes one stable callable while it accepts commands.
    current: Callable[[dict], Future] | None = None


class MusicSession(BehaviorHandler):
    def start(self):
        self.output = Controls()
        self.stack = ExitStack()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.opening = self.pool.submit(self.stack.enter_context, spotify.manage_receiver())

    def ready(self):
        if not self.opening.done():
            return False
        self.opening.result()
        return True

    def close(self):
        self.pool.shutdown()
        self.stack.close()
