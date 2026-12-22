"""GPT-Live WebSocket transport. Only the runtime thread operates robot tools."""

import asyncio
import base64
import json
import logging
from pathlib import Path
from queue import Empty

from websockets.asyncio.client import connect

from ..helpers.voice.worker import VoiceWorker, run_duplex, wait_for_session

URL = "wss://api.openai.com/v1/live/sessions"
PROMPTS = Path(__file__).with_name("prompts")
PERSONALITIES = {path.parent.name: path.parent for path in PROMPTS.glob("personalities/*/interaction.md")}


def session_start(tools, sample_rate):
    def prompt(name):
        base = (PROMPTS / name).read_text(encoding="utf-8").strip()
        style = PERSONALITIES[tools.personality] / name
        extra = style.read_text(encoding="utf-8").strip() if style.is_file() else ""
        actions = ", ".join(tools.command_names) or "none"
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

        await wait_for_session(handshake())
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

        await run_duplex(transmit(), receive())


class LiveWorker(VoiceWorker):
    converse = staticmethod(converse)
