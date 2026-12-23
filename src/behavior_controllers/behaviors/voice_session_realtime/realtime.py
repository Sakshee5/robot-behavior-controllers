"""Realtime WebSocket transport with server speech detection and client response scheduling."""

import asyncio
import base64
import json
from pathlib import Path
from queue import Empty
from urllib.parse import urlencode

from websockets.asyncio.client import connect

from ..helpers.voice.prompts import instructions as prompt_instructions
from ..helpers.voice.worker import VoiceWorker, run_duplex, wait_for_session
from .turns import Turns

URL = "wss://api.openai.com/v1/realtime"
PROMPT = Path(__file__).with_name("prompts") / "system.md"


def session_update(tools, sample_rate):
    instructions = PROMPT.read_text(encoding="utf-8").strip().format(
        identity=tools.identity, actions=", ".join(tools.command_names) or "none",
        interaction=prompt_instructions(tools.prompt_set, "interaction.md"),
        delegation=prompt_instructions(tools.prompt_set, "delegation.md"),
    )
    pcm = {"type": "audio/pcm", "rate": sample_rate}
    functions = [{key: value for key, value in definition.items() if key != "strict"}
                 for definition in tools.definitions.values()]
    return {"type": "session.update", "session": {
        "type": "realtime", "instructions": instructions, "tools": functions,
        "output_modalities": ["audio"],
        "audio": {
            "input": {"format": pcm, "turn_detection": {
                "type": "server_vad", "create_response": False, "interrupt_response": True,
            }},
            "output": {"format": pcm, "voice": "marin"},
        },
    }}


def decode(message):
    event = json.loads(message)
    if event["type"] == "error":
        raise RuntimeError(f"Realtime error: {event['error'].get('message', 'unknown')}")
    return event


class RealtimeWorker(VoiceWorker):
    def __init__(self, audio, tools, model, playback):
        super().__init__(audio, tools)
        self.model = model
        self.playback = playback
        self.turns = Turns()

    async def converse(self, audio, tools, key, connected):
        url = URL + "?" + urlencode({"model": self.model})
        async with connect(url, additional_headers={"Authorization": f"Bearer {key}"},
                           open_timeout=12, close_timeout=1, max_size=1024 * 1024,
                           max_queue=8, compression=None) as socket:
            async def handshake():
                if decode(await socket.recv())["type"] != "session.created":
                    raise RuntimeError("Expected Realtime session.created")
                await socket.send(json.dumps(session_update(tools, audio.sample_rate)))
                while decode(await socket.recv())["type"] != "session.updated":
                    continue

            await wait_for_session(handshake())
            audio.take_input()
            connected.set()
            await run_duplex(self.transmit(socket), self.receive(socket))

    async def transmit(self, socket):
        while True:
            try:
                while True:
                    event = self.playback.truncations.get_nowait()
                    await socket.send(json.dumps(event))
            except Empty:
                pass
            try:
                while True:
                    items, reason = self.tools.replies.get_nowait()
                    for item in items:
                        await socket.send(json.dumps({"type": "conversation.item.create", "item": item}))
                    self.turns.request(reason)
            except Empty:
                pass
            if not self.playback.interrupted.is_set():
                response = self.turns.next_response()
                if response:
                    if not self.audio.enabled:
                        response.setdefault("response", {})["output_modalities"] = ["text"]
                    await socket.send(json.dumps(response))
            pcm = self.audio.take_input()
            if pcm:
                await socket.send(json.dumps({"type": "input_audio_buffer.append",
                                              "audio": base64.b64encode(pcm).decode("ascii")}))
            await asyncio.sleep(.01)

    async def receive(self, socket):
        async for message in socket:
            event = decode(message)
            kind = event["type"]
            if kind == "input_audio_buffer.speech_started":
                self.tools.speech.set()
                self.turns.speaking = True
                self.playback.interrupt()
            elif kind == "input_audio_buffer.speech_stopped":
                self.tools.speech.set()
            elif kind == "input_audio_buffer.committed":
                self.turns.speaking = False
                self.turns.request("user")
            elif kind == "response.output_audio.delta":
                if not self.turns.speaking:
                    self.playback.append(event, base64.b64decode(event["delta"], validate=True))
            elif kind == "response.done":
                # Enforce the notice-only restriction locally as well as on the wire.
                if self.turns.active in ("user", "tools"):
                    self.tools.observe(event["response"])
                self.turns.active = None
        raise RuntimeError("Realtime disconnected")
