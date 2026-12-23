"""Cancellable WebSocket workers. Only the controller thread operates the robot."""

import asyncio
import os
from threading import Event, Thread


async def wait_for_session(handshake):
    # On Python 3.10 wait_for can swallow a stop racing with startup.
    startup = asyncio.create_task(handshake)
    try:
        done, _ = await asyncio.wait({startup}, timeout=15)
        if not done:
            raise TimeoutError("Voice handshake timed out")
        startup.result()
    finally:
        startup.cancel()
        await asyncio.gather(startup, return_exceptions=True)


async def run_duplex(transmit, receive):
    tasks = [asyncio.create_task(transmit), asyncio.create_task(receive)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class VoiceWorker:
    def __init__(self, audio, tools):
        self.audio = audio
        self.tools = tools
        self.error = None
        self.stopping = Event()
        self.connected = Event()
        self.worker = Thread(target=self._run, name=f"robot-{type(self).__name__}")
        self.loop = None
        self.task = None

    def start(self):
        if not os.environ.get("OPENAI_API_KEY"):
            raise ValueError("Set OPENAI_API_KEY in .env or the environment to start voice")
        self.worker.start()

    def _run(self):
        async def main():
            self.loop = asyncio.get_running_loop()
            self.task = asyncio.current_task()
            if self.stopping.is_set():
                return
            await self.converse(self.audio, self.tools, os.environ["OPENAI_API_KEY"], self.connected)
        try:
            asyncio.run(main())
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            self.error = exc

    def active(self):
        return self.worker.is_alive()

    def close(self):
        self.stopping.set()
        if self.worker.is_alive():
            if self.task is not None:
                try:
                    self.loop.call_soon_threadsafe(self.task.cancel)
                except RuntimeError:
                    pass  # The loop already finished.
            self.worker.join(timeout=3)
            if self.worker.is_alive():
                raise RuntimeError("Voice worker shutdown timeout")
