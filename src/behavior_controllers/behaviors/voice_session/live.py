"""GPT-Live WebSocket transport. Only the runtime thread operates robot tools."""

import asyncio
import base64
import json
import logging
import os
from pathlib import Path
from queue import Empty
from threading import Event, Thread

from websockets.asyncio.client import connect

URL = "wss://api.openai.com/v1/live/sessions"
PROMPTS = Path(__file__).with_name("prompts")
PERSONALITIES = {path.parent.name: path.parent for path in PROMPTS.glob("personalities/*/interaction.md")}


def session_start(tools, sample_rate):
    def prompt(name):
        base = (PROMPTS / name).read_text(encoding="utf-8").strip()
        style = PERSONALITIES[tools.personality] / name
        extra = style.read_text(encoding="utf-8").strip() if style.is_file() else ""
        actions = ", ".join(tools.command_names) or "none"
        if "go_to_place" in tools.command_names:
            base += "\n\n" + (PROMPTS / "navigation.md").read_text(encoding="utf-8").strip()
        return base.replace("{personality}", extra).replace("{actions}", actions).replace("{identity}", tools.identity)

    return {"type": "session.start", "session": {
        "model": "gpt-live-1", "instructions": prompt("interaction.md"),
        "audio": {"format": {"type": "audio/pcm", "rate": sample_rate}, "output": {"voice": "marin"}},
        "delegation": {"type": "responses", "responses": {
            "model": "gpt-6.2-sol", "instructions": prompt("delegation.md"),
            "tools": list(tools.definitions.values()),
            "parallel_tool_calls": False}}}}


def decode(message):
    event = json.loads(message)
    if event["type"] == "error":
        error = event.get("error", {})
        detail = error.get("message")
        code = error.get("code", "unknown")
        raise RuntimeError(f"GPT-Live error: {code}" + (f" ({detail})" if detail else ""))
    return event


async def converse(audio, tools, key, connected):
    async with connect(URL, additional_headers={"Authorization": f"Bearer {key}"},
                       open_timeout=12, close_timeout=1, max_size=1024 * 1024,
                       max_queue=8, compression=None) as socket:
        await socket.send(json.dumps(session_start(tools, audio.sample_rate)))

        async def handshake():
            while True:
                kind = decode(await socket.recv())["type"]
                if kind == "session.started":
                    return
                if kind == "session.closed":
                    raise RuntimeError("GPT-Live closed during startup")

        # On Python 3.10 wait_for can swallow a stop racing with session.started.
        startup = asyncio.create_task(handshake())
        try:
            done, _ = await asyncio.wait({startup}, timeout=15)
            if not done:
                raise TimeoutError("GPT-Live handshake timed out")
            startup.result()
        finally:
            startup.cancel()
            await asyncio.gather(startup, return_exceptions=True)
        logging.getLogger(__name__).info("GPT-Live connected")
        audio.take_input()  # Discard samples recorded during connection setup.
        connected.set()

        async def transmit():
            while True:
                try:
                    while True:
                        reply = tools.replies.get_nowait()
                        await socket.send(json.dumps(reply))
                except Empty:
                    pass
                pcm = audio.take_input()
                if pcm:
                    await socket.send(json.dumps({"type": "session.input_audio.append",
                                                  "audio": base64.b64encode(pcm).decode("ascii")}))
                await asyncio.sleep(.01)

        async def receive():
            async for message in socket:
                event = decode(message)
                kind = event["type"]
                if kind == "session.closed":
                    return
                if kind in ("session.input_audio.speech_started", "session.input_audio.speech_stopped",
                            "input_audio_buffer.speech_started", "input_audio_buffer.speech_stopped"):
                    tools.speech.set()
                if kind == "session.output_audio.delta":
                    audio.play(base64.b64decode(event["delta"], validate=True))
                elif kind == "response.event":
                    tools.observe(event)
            raise RuntimeError("GPT-Live disconnected before ending the session")

        tasks = [asyncio.create_task(transmit()), asyncio.create_task(receive())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


class LiveWorker:
    def __init__(self, audio, tools):
        self.audio = audio
        self.tools = tools
        self.error = None
        self.stopping = Event()
        self.connected = Event()
        self.worker = Thread(target=self._run, name="robot-gpt-live")
        self.loop = None
        self.task = None

    def start(self):
        if not os.environ.get("OPENAI_API_KEY"):
            raise ValueError("Set OPENAI_API_KEY in .env or the environment to start GPT-Live")
        self.worker.start()

    def _run(self):
        async def main():
            self.loop = asyncio.get_running_loop()
            self.task = asyncio.current_task()
            if self.stopping.is_set():
                return
            await converse(self.audio, self.tools, os.environ["OPENAI_API_KEY"], self.connected)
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
