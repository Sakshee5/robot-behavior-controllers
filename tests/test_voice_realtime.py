"""Exercise the Realtime wire protocol and robot actions without network or hardware."""

import asyncio
import base64
import json
import os
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

import numpy as np

from behavior_adapter import load_manifest
from behavior_controllers.behaviors import CATALOG
from behavior_controllers.behaviors.helpers.voice.audio import VoiceAudio
from behavior_controllers.behaviors.helpers.voice.prompt_catalog import PROMPT_SETS
from behavior_controllers.behaviors.voice_session_realtime.playback import Playback
from behavior_controllers.behaviors.voice_session_realtime.realtime import RealtimeWorker, session_update
from behavior_controllers.behaviors.voice_session_realtime.tools import RealtimeTools
from behavior_controllers.behaviors.voice_session_realtime.turns import Turns
from behavior_controllers.deployment import build
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import Behavior, Execution
from helpers import PROFILES, custom_prompt_set

VOICE = "voice_session_realtime"


def call(tool="list_active_runs", **arguments):
    return {"type": "function_call", "status": "completed", "name": tool,
            "call_id": "call_1", "arguments": json.dumps(arguments)}


class Socket:
    def __init__(self):
        self.sent = []
        self.events = asyncio.Queue()
        self.send_event("session.created")

    def send_event(self, kind, **payload):
        self.events.put_nowait(json.dumps({"type": kind, **payload}))

    async def send(self, data):
        self.sent.append(json.loads(data))

    async def recv(self):
        return await self.events.get()

    async def __aiter__(self):
        while True:
            yield await self.recv()


class RealtimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ctx = Mock(can_trigger_actions=True)
        self.ctx.commands.return_value = {"spin": CATALOG["spin"]}
        self.ctx.active_runs.return_value = []
        self.tools = RealtimeTools(self.ctx, "Atlas", "expressive")
        self.audio = VoiceAudio(24000, 24000)
        self.playback = Playback(self.audio)
        self.worker = RealtimeWorker(self.audio, self.tools, "gpt-realtime", self.playback)
        self.socket = Socket()

    async def until(self, predicate):
        async def wait():
            while not predicate():
                if self.task.done():
                    self.task.result()
                await asyncio.sleep(.002)
        await asyncio.wait_for(wait(), 2)

    async def start_session(self):
        connection = patch("behavior_controllers.behaviors.voice_session_realtime.realtime.connect")
        connect = connection.start()
        self.addCleanup(connection.stop)
        connect.return_value.__aenter__.return_value = self.socket
        self.task = asyncio.create_task(self.worker.converse(self.audio, self.tools, "offline", self.worker.connected))
        self.addAsyncCleanup(self.stop_session)
        await self.until(lambda: self.socket.sent)
        self.assertEqual(connect.call_args.args[0], "wss://api.openai.com/v1/realtime?model=gpt-realtime")

    async def stop_session(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    def test_realtime_combines_both_prompts_without_changing_tools(self):
        default = session_update(self.tools, 24000)["session"]
        with custom_prompt_set() as name:
            session = session_update(RealtimeTools(self.ctx, "Atlas", name), 24000)["session"]
        self.assertIn("Speak gruffly.", session["instructions"])
        self.assertIn("Choose one gesture.", session["instructions"])
        self.assertEqual(session["tools"], default["tools"])
        self.assertNotIn("SpawnThinking", default["instructions"])
        self.assertIn("Atlas", session["instructions"])
        for name in ("interaction.md", "delegation.md"):
            cue = (PROMPT_SETS["expressive"] / name).read_text(encoding="utf8").strip()
            self.assertIn(cue, default["instructions"])
            self.assertNotIn(cue, session["instructions"])

    def test_noodle_tool_schemas_have_object_roots_and_preserve_action_arguments(self):
        profile = PROFILES / "lamp_noodle/laptop.yaml"
        plan, _ = build(profile, manifest=profile.with_suffix(".manifest.json"), model=profile)
        voice = plan.entries.get(VOICE) or plan.entries["voice_session_live"]
        commands = {name: plan.entries[name].spec for name in voice.delegates}
        self.ctx.commands.return_value = commands
        tools = RealtimeTools(self.ctx, "Noodle", "expressive")
        session = session_update(tools, 24000)["session"]
        schemas = {tool["name"]: tool["parameters"] for tool in session["tools"]}
        for name, schema in schemas.items():
            with self.subTest(tool=name):
                self.assertEqual(schema["type"], "object")
                self.assertFalse({"anyOf", "oneOf", "allOf", "enum", "const", "not"} & schema.keys())
        run = schemas["run_behavior"]
        self.assertEqual(run["required"], ["behavior"])
        variants = run["properties"]["behavior"]["anyOf"]
        by_name = {v["properties"]["name"]["enum"][0]: v["properties"]["arguments"] for v in variants}
        self.assertEqual(by_name, {name: spec.interface.arguments for name, spec in commands.items()})

    async def test_handshake_audio_function_result_and_continuation(self):
        await self.start_session()
        sent = self.socket.sent
        self.assertFalse(self.worker.connected.is_set())
        self.assertEqual(sent[0]["type"], "session.update")
        settings = sent[0]["session"]
        self.assertIn("Atlas", settings["instructions"])
        self.assertIn("spin", settings["instructions"])
        self.assertNotIn("delegation", settings)
        self.assertFalse(settings["audio"]["input"]["turn_detection"]["create_response"])
        self.assertEqual(settings["audio"]["output"]["format"]["rate"], 24000)
        self.assertTrue(all("strict" not in tool for tool in settings["tools"]))
        self.socket.send_event("session.updated")
        await self.until(self.worker.connected.is_set)
        self.audio.receive([np.ones(481, dtype=np.float32)])
        await self.until(lambda: len(sent) == 2)
        self.assertEqual(sent[1]["type"], "input_audio_buffer.append")
        self.assertEqual(len(base64.b64decode(sent[1]["audio"])), 960)

        self.socket.send_event("input_audio_buffer.speech_started")
        await self.until(self.playback.interrupted.is_set)
        self.assertTrue(self.tools.speech.is_set())
        speaker = Mock()
        speaker.poll.return_value = {"queued_frames": 0, "available_frames": 2400}
        self.playback.write(speaker, speaker.poll())
        self.socket.send_event("input_audio_buffer.speech_stopped")
        self.socket.send_event("input_audio_buffer.committed")
        await self.until(lambda: len(sent) == 3)
        self.assertEqual(sent[2], {"type": "response.create"})
        self.socket.send_event("response.done", response={"status": "completed", "output": [call()]})
        await self.until(lambda: not self.tools.requests.empty())
        self.ctx.active_runs.assert_not_called()
        self.tools.service()
        await self.until(lambda: len(sent) == 5)
        self.assertEqual(sent[3]["type"], "conversation.item.create")
        self.assertEqual(sent[3]["item"]["type"], "function_call_output")
        self.assertEqual(sent[3]["item"]["call_id"], "call_1")
        self.assertEqual(json.loads(sent[3]["item"]["output"])["result"], {"runs": []})
        self.assertEqual(sent[4], {"type": "response.create"})

        pcm = np.ones(481, dtype="<i2").tobytes()
        self.socket.send_event("response.output_audio.delta", item_id="speech", content_index=0,
                               delta=base64.b64encode(pcm).decode())
        await self.until(lambda: self.playback.frames)
        self.playback.write(speaker, speaker.poll())
        self.assertEqual(len(speaker.append.call_args.args[0]), 480)
        speaker.poll.return_value["queued_frames"] = 240
        self.socket.send_event("input_audio_buffer.speech_started")
        await self.until(self.playback.interrupted.is_set)
        self.playback.write(speaker, speaker.poll())
        await self.until(lambda: len(sent) == 6)
        self.assertEqual(sent[5], {"type": "conversation.item.truncate", "item_id": "speech",
                                   "content_index": 0, "audio_end_ms": 10})

    async def test_notice_cannot_trigger_a_tool_call_even_if_returned(self):
        await self.start_session()
        self.socket.send_event("session.updated")
        self.tools.commentary({"event": "reminder_due", "message": "Lunch"})
        await self.until(lambda: len(self.socket.sent) == 3)
        self.assertEqual(self.socket.sent[-1]["response"]["tool_choice"], "none")
        self.socket.send_event("response.done", response={"status": "completed", "output": [call()]})
        await self.until(lambda: self.worker.turns.active is None)
        self.assertTrue(self.tools.requests.empty())

    def test_playback_batches_short_deltas_and_respects_device_capacity(self):
        speaker = Mock()
        state = {"available_frames": 360, "queued_frames": 0}
        speaker.poll.return_value = state
        for item, size in (("first", 241), ("first", 240), ("second", 240)):
            self.playback.append({"item_id": item, "content_index": 0}, bytes(2 * size))
        self.playback.write(speaker, speaker.poll())
        self.assertEqual(len(speaker.append.call_args.args[0]), 360)
        self.assertEqual(self.playback.frames, 360)
        state.update(available_frames=0, queued_frames=360)
        self.playback.write(speaker, speaker.poll())
        speaker.append.assert_called_once()
        state.update(available_frames=360, queued_frames=0)
        self.playback.write(speaker, speaker.poll())
        self.assertEqual(len(speaker.append.call_args.args[0]), 120)
        state.update(queued_frames=120)
        self.playback.write(speaker, speaker.poll())
        self.assertEqual(speaker.append.call_count, 2)
        self.playback.interrupt()
        self.playback.write(speaker, speaker.poll())
        self.assertEqual(self.playback.frames, 0)
        truncations = [self.playback.truncations.get_nowait() for _ in range(2)]
        self.assertEqual({t["item_id"]: t["audio_end_ms"] for t in truncations}, {"first": 15, "second": 0})

    async def test_session_error_never_marks_ready(self):
        await self.start_session()
        self.socket.send_event("error", error={"message": "Model unavailable"})
        with self.assertRaisesRegex(RuntimeError, "Model unavailable"):
            await asyncio.wait_for(self.task, 1)
        self.assertFalse(self.worker.connected.is_set())

    def test_key_required(self):
        with patch.dict(os.environ, OPENAI_API_KEY=""), self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
            self.worker.start()

    def test_failed_incomplete_early_and_duplicate_calls_cannot_actuate(self):
        for status in ("cancelled", "failed", "incomplete"):
            self.tools.observe({"status": status, "output": [call()]})
        self.tools.observe({"status": "completed", "output": [dict(call(), status="incomplete")]})
        self.ctx.can_trigger_actions = False
        response = {"status": "completed", "output": [call()]}
        self.tools.observe(response)
        self.assertTrue(self.tools.requests.empty())
        self.ctx.can_trigger_actions = True
        self.tools.observe(response)
        self.tools.observe(response)
        self.tools.service()
        self.tools.service()
        self.ctx.active_runs.assert_called_once()

    def test_notice_during_response_waits_and_cannot_start_actions(self):
        turns = Turns()
        turns.request("user")
        self.assertEqual(turns.next_response(), {"type": "response.create"})
        self.tools.commentary({"event": "reminder_due", "message": "Lunch"})
        items, reason = self.tools.replies.get_nowait()
        self.assertIn("Lunch", items[0]["content"][0]["text"])
        turns.request(reason)
        self.assertIsNone(turns.next_response())
        turns.active = None
        self.assertEqual(turns.next_response()["response"], {"tool_choice": "none"})
        self.tools.commentary({"event": "woke_up"})
        self.assertIsNone(self.tools.replies.get_nowait()[1])


class Count(BehaviorHandler):
    def poll(self):
        return {"count": 7}


class RealtimeRuntimeTests(unittest.TestCase):
    def test_real_controller_validates_and_executes_only_permitted_calls(self):
        path = PROFILES / "turtlebot3/companion.manifest.json"
        providers = load_manifest(path, "turtlebot3", "companion")
        laptop = Mock()
        laptop.describe.return_value = next(p.describe() for p in providers if p.describe()["provider"] == "laptop")
        laptop.open.return_value = nullcontext(laptop)
        laptop.read_since.return_value = (1, ())
        laptop.start.return_value.poll.return_value = {"status": "running", "queued_frames": 0}
        catalog = {VOICE: CATALOG[VOICE], "count": Behavior(name="count", execution=Execution(handler=Count))}
        plan = resolve("turtlebot3", catalog, catalog, [laptop], delegations=[(VOICE, "count")])
        with patch("behavior_controllers.behaviors.voice_session_realtime.handler.RealtimeWorker"), \
                Runtime(plan, None) as runtime:
            handler = runtime.by_name(VOICE).handler
            tools = handler.tools
            for key, payload, expected in (
                ("missing", {}, "FAILED"),
                ("forbidden", {"behavior": {"name": "spin"}}, "FAILED"),
                ("invalid", {"behavior": {"name": "count", "arguments": {"extra": 1}}}, "FAILED"),
                ("valid", {"behavior": {"name": "count", "arguments": {}, "wait_for_completion": True}}, "SUCCESS"),
            ):
                item = call("run_behavior", **payload)
                item["call_id"] = key
                tools.observe({"status": "completed", "output": [item]})
                for _ in range(5):
                    runtime.tick()
                items, reason = tools.replies.get_nowait()
                self.assertEqual(reason, "tools")
                result = json.loads(items[0]["output"])
                self.assertEqual(result["status"], expected)
            self.assertEqual(result["result"], {"count": 7})
            handler.suspend({"audio.output"})
            handler.playback.append({"item_id": "muted", "content_index": 0}, bytes(480))
            self.assertFalse(handler.playback.chunks)
            handler.resume({"audio.output"})
            self.assertTrue(handler.audio.enabled)
