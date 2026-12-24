"""Verify Microduck profile resolution without the simulator or a running server."""

import json
from contextlib import nullcontext
from importlib.util import find_spec
from threading import Thread
from time import monotonic
from urllib.request import urlopen
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from behavior_adapter import schemas
from behavior_controllers.api import Server
from behavior_controllers.behaviors import CATALOG
from behavior_controllers.behaviors.voice_session_live.live import session_start
from behavior_controllers.behaviors.helpers.voice.tool_definitions import definitions
from behavior_controllers.deployment import build
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.schema.dependencies import operation, stream

from helpers import PROFILES
from test_adapter_contract import ProviderContract


COMPANION = PROFILES / "microduck/companion.yaml"


def companion_fixture(clock=monotonic):
    plan, _ = build(COMPANION, robot_port=None)
    plan.robot = "duck_voice_fixture"
    for key, manifest in plan.manifests.items():
        device = Mock(spec_set=["describe", "open", "latest", "read_since", "start"])
        device.describe.return_value = manifest
        device.open.return_value = nullcontext(device)
        plan.providers[key] = device
    plan.providers["duck"].latest.return_value = (0, {"policy": "walk"})
    plan.providers["camera"].latest.side_effect = lambda _: (clock(), {"seen": False})
    laptop = plan.providers["laptop"]
    laptop.read_since.return_value = (1, ())
    laptop.start.return_value.poll.return_value = {"status": "running"}
    return plan, laptop


class MicroduckTests(TestCase):
    def test_motion_and_interrupts(self):
        plan, factory = build(COMPANION, robot_port=None)
        self.assertIsNone(factory)
        self.assertEqual(plan.state_stream, ("duck", "duck.state"))
        entries = plan.entries
        self.assertEqual(entries["walk"].resources.required, {"duck.legs": "write"})
        expressions = {"angry", "cheer", "curious_chirp", "defiant", "devastated", "impatient", "laugh",
                       "mock", "nod", "nod_fast", "ponder", "sad", "shake_head"}
        moves = {"sit", "stand", "neutral", "happy_hop", "flamingo", "running", "mad_spin", "moonwalk",
                 "polite_bow", "kick_left", "kick_right", "ground_pick", "play_soccer", "find_ball", "find_and_play_soccer"}
        self.assertEqual(set(entries), moves | expressions |
                         {"walk", "voice_session_live", "detect_ball", "wander", "autonomy"})
        self.assertEqual(entries["wander"].resources.required, {"duck.state": "read", "duck.depth": "read"})
        self.assertEqual(entries["wander"].resources.optional["wander"],
                         {"duck.head": "write", "duck.legs": "write"})
        self.assertEqual(entries["voice_session_live"].resources.lends_to,
                         {name: ["audio.output"] for name in expressions})
        for name in expressions:
            self.assertEqual(entries[name].resources.required,
                             {"duck.head": "write", "duck.legs": "write", "audio.output": "write"})
        for name in moves:
            claims = {"duck.head": "write", "duck.legs": "write"}
            if name in {"find_ball", "find_and_play_soccer"}:
                claims.update({"duck.state": "read", "duck.depth": "read"})
            self.assertEqual(entries[name].resources.required, claims)
        self.assertEqual(set(entries["neutral"].resources.interrupts),
                         {"walk", "happy_hop", "play_soccer", "find_ball", "find_and_play_soccer"})

    def test_studio_and_planner_use_catalog_descriptions(self):
        plan, _ = build(COMPANION, robot_port=None)
        behaviors = plan.describe()["behaviors"]
        actions = behaviors["voice_session_live"]["communication"]["delegates"]
        self.assertEqual(set(actions), set(plan.entries) - {"voice_session_live", "detect_ball", "autonomy"})
        tools = definitions({name: plan.entries[name].spec for name in actions})
        variants = tools["run_behavior"]["parameters"]["anyOf"]
        cues = {v["properties"]["name"]["enum"][0]: v["properties"]["name"]["description"]
                for v in variants}
        self.assertEqual(cues, {name: CATALOG[name].description for name in actions})
        self.assertEqual(cues, {name: behaviors[name]["description"] for name in actions})
        self.assertTrue(all(cues.values()))
        self.assertIn("hops", cues["happy_hop"])
        self.assertIn("chirp", cues["curious_chirp"])
        self.assertIn("happy_hop", cues["cheer"])
        self.assertIn("feet down", cues["cheer"])
        self.assertIn("seated", cues["devastated"])

    def test_companion_requires_laptop_audio(self):
        plan, _ = build(COMPANION, robot_port=None)
        self.assertEqual(plan.entries["voice_session_live"].resources.required,
                         {"audio.input": "read", "audio.output": "write"})

    @patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
    def test_companion_starts_voice_without_studio(self, worker):
        plan, laptop = companion_fixture()
        with Runtime(plan, None) as runtime:
            self.assertTrue(runtime.ready)
            worker.return_value.start.assert_called_once()
            laptop.latest.assert_called_once_with("audio.input")
            laptop.read_since.assert_any_call("audio.input", None)
            laptop.start.assert_called_once_with("stream_audio", {})
            voice = runtime.by_name("voice_session_live").handler
            self.assertIn("cheer", voice.tools.command_names)
            self.assertIn("Microduck", session_start(voice.tools, 24000)["session"]["instructions"])
            runtime.tick()
            laptop.read_since.assert_called_with("audio.input", 1)
        worker.return_value.close.assert_called_once()
        laptop.start.return_value.cancel.assert_called_once()

    @patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
    def test_delegated_expression_borrows_only_the_speaker(self, worker):
        plan, laptop = companion_fixture()
        duck = plan.providers["duck"]
        handle = duck.start.return_value
        handle.poll.return_value = {"status": "running", "committed": True}
        with Runtime(plan, None) as rt:
            voice = rt.by_name("voice_session_live")
            ticket = voice.handler.ctx.request("cheer", {}, "call-1", authority="explicit")
            rt.tick()
            loan = ticket.receipt()["resources"]["borrowed_from"]
            self.assertEqual(loan["audio.output"]["run_id"], voice.id)
            self.assertEqual(voice.receipt()["resources"]["held"], {"audio.input": "read"})
            laptop.start.return_value.cancel.assert_called_once()
            calls = laptop.read_since.call_count
            voice.handler.audio.play(b"\x01\x00" * 480)
            rt.tick()
            self.assertGreater(laptop.read_since.call_count, calls)
            laptop.start.assert_called_once_with("stream_audio", {})

            handle.poll.return_value = {"status": "completed", "result": {"action": "cheer", "duration_s": 3.4}}
            rt.tick()
            self.assertEqual(ticket.receipt()["status"], "SUCCESS")
            self.assertEqual(voice.receipt()["resources"]["held"]["audio.output"], "write")
            rt.tick()
            self.assertEqual(laptop.start.call_count, 2)
            laptop.start.return_value.append.assert_not_called()
            voice.handler.audio.play(b"\x02\x00" * 480)
            rt.tick()
            laptop.start.return_value.append.assert_called_once()
            worker.return_value.start.assert_called_once()

    @patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
    def test_telemetry_blocks_motion_before_acquisition_and_recovers(self, worker):
        plan, laptop = companion_fixture()
        duck = plan.providers["duck"]
        def without_state(stream):
            if stream == "duck.state":
                raise RuntimeError("state link lost")
            return 0, {}

        duck.latest.side_effect = without_state
        with Runtime(plan, None) as rt:
            voice = rt.by_name("voice_session_live")
            motion = rt.start("walk")
            request = voice.handler.ctx.request("cheer", {}, "call-1", authority="explicit")
            rt.tick()
            for receipt in (motion, request.receipt()):
                self.assertEqual(receipt["reason"], "state_unavailable")
                self.assertEqual(receipt["category"], "DEPENDENCY_FAILURE")
                self.assertNotIn("acquiring", receipt["events"])
            self.assertTrue(rt.ready)
            self.assertIs(rt.by_name("voice_session_live"), voice)
            duck.start.assert_not_called()
            worker.return_value.close.assert_not_called()
            laptop.read_since.assert_called_with("audio.input", 1)
            with Server(rt, 0) as server:
                thread = Thread(target=server.serve_forever, args=(.01,))
                thread.start()
                try:
                    url = f"http://127.0.0.1:{server.server_port}/api/v1/state?pose=0"
                    with urlopen(url, timeout=2) as response:
                        status = json.load(response)
                    self.assertTrue(status["ready"])
                    self.assertEqual(status["health"], "DEGRADED")
                    self.assertEqual(status["fault"], "state link lost")
                    self.assertEqual(set(status["blocked_actions"]),
                                     set(plan.entries) - {"voice_session_live", "detect_ball", "wander", "autonomy"})
                    duck.latest.side_effect = None
                    duck.latest.return_value = (0, {})
                    with urlopen(url, timeout=2) as response:
                        self.assertEqual(json.load(response)["blocked_actions"], [])
                finally:
                    server.shutdown()
                    thread.join()
            duck.start.assert_not_called()
            duck.start.return_value.poll.return_value = {"status": "running"}
            self.assertEqual(rt.start("walk")["status"], "RUNNING")

    @patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
    def test_cancelling_a_committed_action_keeps_claims_and_services_running(self, worker):
        plan, laptop = companion_fixture(lambda: now)
        handle = plan.providers["duck"].start.return_value
        handle.poll.return_value = {"status": "running", "committed": True}
        now = 0
        with Runtime(plan, None, clock=lambda: now) as rt:
            for action, duration in (("sit", 2.2), ("cheer", 3.4), ("devastated", 8.6)):
                with self.subTest(action=action):
                    handle.poll.return_value = {"status": "running", "committed": True}
                    key = rt.start(action)["run_id"]
                    cancelled = rt.cancel(key)
                    self.assertEqual(cancelled["phase"], "FINALIZING")
                    self.assertEqual(cancelled["status"], "RUNNING")
                    self.assertEqual(cancelled["resources"]["held"], plan.entries[action].resources.required)
                    calls = laptop.read_since.call_count
                    now += duration
                    rt.tick()
                    self.assertGreater(laptop.read_since.call_count, calls)
                    voice = rt.by_name("voice_session_live")
                    self.assertEqual(voice.handler.audio.enabled, action == "sit")
                    self.assertEqual(rt.start("laugh")["reason"], "resource_busy")
                    handle.poll.return_value = {"status": "completed", "result": {}}
                    rt.tick()
                    self.assertEqual(rt.get(key)["status"], "CANCELLED")
                    self.assertFalse(rt.get(key)["resources"]["held"])
                    self.assertTrue(voice.handler.audio.enabled)
                    self.assertTrue(rt.ready)
            worker.return_value.close.assert_not_called()

    @patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
    def test_stalled_commitment_faults_at_the_cleanup_deadline(self, worker):
        plan, _ = companion_fixture(lambda: now)
        plan.providers["duck"].start.return_value.poll.return_value = {"status": "running", "committed": True}
        now = 0
        with Runtime(plan, None, clock=lambda: now) as rt:
            key = rt.start("cheer")["run_id"]
            self.assertEqual(rt.cancel(key)["phase"], "FINALIZING")
            now += plan.entries["cheer"].spec.timeouts.cleanup_s
            with self.assertLogs(level="ERROR"):
                rt.tick()
            self.assertEqual(rt.get(key)["reason"], "cleanup_timeout")
            self.assertFalse(rt.ready)
            self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")

    @patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
    def test_voice_wander_yields_to_automatic_play_and_expression(self, worker):
        now = 0
        plan, _ = companion_fixture(lambda: now)
        duck = plan.providers["duck"]
        handles = []

        def start(name, arguments):
            handle = Mock()
            handle.poll.return_value = {"status": "running"}
            handles.append((name, handle))
            return handle

        duck.start.side_effect = start
        with Runtime(plan, clock=lambda: now) as rt:
            voice = rt.by_name("voice_session_live").handler.ctx
            self.assertIsNone(rt.by_name("wander"))
            voice.request("wander", {}, "explore", authority="explicit")
            rt.tick()
            wander = rt.by_name("wander")
            self.assertEqual(handles[0][0], "wander")
            now += 13  # Allow the quiet period after the voice request.
            rt.by_name("autonomy").handler.brain.rng.seed(1)
            plan.providers["camera"].latest.side_effect = lambda _: (now, {"seen": True})
            for _ in range(8):
                now += .1
                rt.tick()
            game = rt.by_name("play_soccer")
            self.assertEqual(handles[-1][0], "play_soccer")
            handles[0][1].cancel.assert_called_once()
            voice.request("nod", {}, "gesture", authority="explicit")
            rt.tick()
            self.assertEqual(handles[-1][0], "nod")
            handles[1][1].cancel.assert_called_once()
            handles[-1][1].poll.return_value = {
                "status": "completed", "result": {"action": "nod", "duration_s": 1.0}}
            for _ in range(4):
                rt.tick()
            self.assertIs(rt.by_name("play_soccer"), game)
            self.assertEqual(handles[-1][0], "play_soccer")
            voice.cancel_run(game.id)
            for _ in range(5):
                now += .2
                rt.tick()
            self.assertEqual([name for name, _ in handles],
                             ["wander", "play_soccer", "nod", "play_soccer", "wander"])
            self.assertIs(rt.by_name("wander"), wander)
            voice.cancel_run(wander.id)
            handles[-1][1].cancel.assert_called_once()
            self.assertIs(rt.by_name("voice_session_live").handler.ctx, voice)

    def test_walk_form_validates_direction_and_duration(self):
        plan, _ = build(COMPANION, robot_port=None)
        schema = plan.entries["walk"].spec.interface.arguments
        self.assertEqual(schemas.validate_payload(schema, {}, defaults=True),
                         {"direction": "forward", "duration_s": 3})
        for invalid in ({"direction": "sideways"}, {"duration_s": 9}, {"speed": 2}):
            with self.assertRaises(ValueError):
                schemas.validate_payload(schema, invalid)


@skipUnless(find_spec("microduck_adapter"), "Requires the Microduck adapter")
class DuckContractTests(ProviderContract, TestCase):
    robot_id = "microduck"
    sensor = stream("duck.state", "microduck-state.v1")
    command = operation("walk", input="walk.v1", output=schemas.PLAYBACK, access="write")
    arguments = {"duration_s": 8}

    def make_provider(self):
        from microduck_adapter.provider import DuckProvider

        robot = Mock()
        robot.latest.return_value = monotonic(), {
            "policy": "walk", "head": [0] * 4, "move": {"applied": [0.0] * 3}, "odom": {}, "loop": {},
            "safety": {"fallen": False, "limp": False, "picked_up": False},
        }
        return DuckProvider(connection=lambda: nullcontext(lambda: robot))

    @patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
    def test_interruption_waits_for_committed_hop_but_cancels_preparation(self, worker):
        plan, _ = companion_fixture()
        plan.providers["duck"] = self.make_provider()
        with patch("microduck_adapter.depth.Depth.latest", return_value=(0, {})), Runtime(plan, None) as rt:
            robot = rt.sessions["duck"].current()
            first = rt.start("happy_hop")["run_id"]
            rt.cancel(first)
            self.assertFalse(any(c.args[0] == "do" for c in robot.command.call_args_list))
            second = rt.start("happy_hop")["run_id"]
            motion = rt.sessions["duck"].active
            motion.start -= 1.1
            rt.tick()
            robot.latest.return_value[1]["policy"] = "happy-hop"
            neutral = rt.start("neutral")["run_id"]
            rt.tick()
            self.assertEqual(rt.get(second)["phase"], "FINALIZING")
            self.assertEqual(rt.get(neutral)["phase"], "ACQUIRING")
            robot.latest.return_value[1]["policy"] = "walk"
            motion.start -= 2.3
            rt.tick()
            self.assertEqual(rt.get(second)["reason"], "interrupted")
            self.assertEqual(rt.get(neutral)["status"], "SUCCESS")

    def test_companion_inventory(self):
        from microduck_adapter.audio import AudioProvider
        from microduck_adapter.camera import CameraProvider

        plan, _ = build(COMPANION, robot_port=None)
        self.assertEqual(plan.manifests, {"duck": self.make_provider().describe(),
                                         "camera": CameraProvider().describe(),
                                         "laptop": AudioProvider().describe()})
