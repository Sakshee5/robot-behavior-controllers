"""Verify Microduck profile resolution without the simulator or a running server."""

import json
from contextlib import nullcontext
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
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
from behavior_controllers.deployment import build, plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.schema.dependencies import operation, stream

from helpers import PROFILES
from test_adapter_contract import ProviderContract


class MicroduckTests(TestCase):
    def test_sim_motion_and_interrupts(self):
        plan, factory = build(PROFILES / "microduck/sim.yaml", robot_port=None)
        self.assertIsNone(factory)
        self.assertEqual(plan.state_stream, ("duck", "duck.state"))
        entries = plan.entries
        self.assertEqual(entries["walk"].resources.required, {"duck.legs": "write"})
        expressions = {"angry", "cheer", "curious", "defiant", "devastated", "impatient", "laugh",
                       "mmh", "mock", "no", "sad", "yes", "yes_fast"}
        moves = {"sit", "stand", "neutral", "excited", "flamingo", "running", "mad_spin", "moonwalk",
                 "polite_bow", "kick_left", "kick_right", "ground_pick"}
        self.assertEqual(set(entries), moves | expressions | {"walk"})
        for name in expressions:
            self.assertEqual(entries[name].resources.required,
                             {"duck.head": "write", "duck.legs": "write", "duck.voice": "write"})
        for name in moves:
            self.assertEqual(entries[name].resources.required,
                             {"duck.head": "write", "duck.legs": "write"})
        self.assertEqual(set(entries["neutral"].resources.interrupts),
                         {"walk", "excited"})

    def test_planner_receives_profile_cues_without_changing_shared_specs(self):
        original = CATALOG["excited"].description
        plan, _ = build(PROFILES / "microduck/sim.yaml", robot_port=None)
        tools = definitions({name: entry.spec for name, entry in plan.entries.items()})
        variants = tools["run_behavior"]["parameters"]["anyOf"]
        cues = {v["properties"]["name"]["enum"][0]: v["properties"]["name"]["description"]
                for v in variants}
        self.assertEqual(set(cues), set(plan.entries))
        self.assertTrue(all(cues.values()))
        self.assertIn("hops", cues["excited"])
        self.assertIn("feet down", cues["cheer"])
        self.assertIn("seated", cues["devastated"])
        self.assertNotEqual(original, cues["excited"])
        self.assertEqual(CATALOG["excited"].description, original)

    def test_descriptions_require_enabled_names_and_nonempty_text(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "microduck" / "sim.yaml"
            path.parent.mkdir()
            for value in ("[]", "{laugh: hello}", "{sit: 5}", "{sit: ' '}"):
                path.write_text(f"behaviors: [sit]\ndescriptions: {value}\n")
                with self.assertRaisesRegex(ValueError, "descriptions"):
                    profile(path)

    def test_companion_delegates_the_same_actions_and_cues(self):
        manual, _ = build(PROFILES / "microduck/sim.yaml", robot_port=None)
        plan, _ = build(PROFILES / "microduck/companion.yaml", robot_port=None)
        actions = plan.describe()["behaviors"]["voice_session_live"]["communication"]["delegates"]
        self.assertEqual(set(actions), set(manual.entries))
        self.assertEqual(set(plan.entries), set(manual.entries) | {"voice_session_live"})
        for name in actions:
            self.assertEqual(plan.entries[name].spec.description, manual.entries[name].spec.description)
        self.assertEqual(plan.entries["voice_session_live"].resources.required,
                         {"audio.input": "read", "audio.output": "write"})

    def companion(self):
        plan, _ = build(PROFILES / "microduck/companion.yaml", robot_port=None)
        plan.robot = "duck_voice_fixture"
        for key, manifest in plan.manifests.items():
            device = Mock(spec_set=["describe", "open", "latest", "read_since", "start"])
            device.describe.return_value = manifest
            device.open.return_value = nullcontext(device)
            plan.providers[key] = device
        plan.providers["duck"].latest.return_value = (0, {})
        laptop = plan.providers["laptop"]
        laptop.read_since.return_value = (1, ())
        laptop.start.return_value.poll.return_value = {"status": "running"}
        return plan, laptop

    @patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
    def test_companion_starts_voice_without_studio(self, worker):
        plan, laptop = self.companion()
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
    def test_telemetry_blocks_motion_before_acquisition_and_recovers(self, worker):
        plan, laptop = self.companion()
        duck = plan.providers["duck"]
        duck.latest.side_effect = RuntimeError("state link lost")
        with Runtime(plan, None) as rt:
            voice = rt.by_name("voice_session_live")
            motion = rt.start("walk")
            request = voice.handler.ctx.request("cheer", {}, "call-1", requested=True)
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
                    self.assertEqual(set(status["blocked_actions"]), set(plan.entries) - {"voice_session_live"})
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
        plan, laptop = self.companion()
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
                    self.assertEqual(rt.start("laugh")["reason"], "resource_busy")
                    handle.poll.return_value = {"status": "completed", "result": {}}
                    rt.tick()
                    self.assertEqual(rt.get(key)["status"], "CANCELLED")
                    self.assertFalse(rt.get(key)["resources"]["held"])
                    self.assertTrue(rt.ready)
            worker.return_value.close.assert_not_called()

    def test_stalled_commitment_faults_at_the_cleanup_deadline(self):
        plan, _ = build(PROFILES / "microduck/sim.yaml", robot_port=None)
        plan.robot = "duck_deadline_fixture"
        device = Mock(spec_set=["describe", "open", "latest", "start"])
        device.describe.return_value = plan.manifests["duck"]
        device.open.return_value = nullcontext(device)
        device.latest.return_value = (0, {})
        device.start.return_value.poll.return_value = {"status": "running", "committed": True}
        plan.providers["duck"] = device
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

    def test_walk_form_uses_sim_limits(self):
        plan, _ = build(PROFILES / "microduck/sim.yaml", robot_port=None)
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

    def test_inventory_matches_offline_profile(self):
        plan, _ = build(PROFILES / "microduck/sim.yaml", robot_port=None)
        self.assertEqual(plan.manifests["duck"], self.make_provider().describe())

    def test_interruption_waits_for_committed_hop_but_cancels_preparation(self):
        provider = self.make_provider()
        plan, _ = plan_from_profile(profile(PROFILES / "microduck/sim.yaml"), [provider])
        plan.robot = "duck_policy_fixture"
        with Runtime(plan, None) as rt:
            robot = rt.sessions["duck"].current()
            first = rt.start("excited")["run_id"]
            rt.cancel(first)
            self.assertFalse(any(c.args[0] == "do" for c in robot.command.call_args_list))
            second = rt.start("excited")["run_id"]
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

        plan, _ = build(PROFILES / "microduck/companion.yaml", robot_port=None)
        self.assertEqual(plan.manifests, {"duck": self.make_provider().describe(),
                                         "laptop": AudioProvider().describe()})
