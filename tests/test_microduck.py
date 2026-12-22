"""Verify Microduck profile resolution without the simulator or a running server."""

from contextlib import nullcontext
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from behavior_adapter import schemas
from behavior_controllers.behaviors import CATALOG
from behavior_controllers.behaviors.voice_session.live import session_start
from behavior_controllers.behaviors.voice_session.tools import definitions
from behavior_controllers.deployment import build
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
        actions = plan.describe()["behaviors"]["voice_session"]["communication"]["delegates"]
        self.assertEqual(set(actions), set(manual.entries))
        self.assertEqual(set(plan.entries), set(manual.entries) | {"voice_session"})
        for name in actions:
            self.assertEqual(plan.entries[name].spec.description, manual.entries[name].spec.description)
        self.assertEqual(plan.entries["voice_session"].resources.required,
                         {"audio.input": "read", "audio.output": "write"})

    def companion(self):
        plan, _ = build(PROFILES / "microduck/companion.yaml", robot_port=None)
        plan.robot = "duck_voice_fixture"
        for key, manifest in plan.manifests.items():
            device = Mock(spec_set=["describe", "open", "latest", "read_since", "start"])
            device.describe.return_value = manifest
            device.open.return_value = nullcontext(device)
            plan.providers[key] = device
        laptop = plan.providers["laptop"]
        laptop.read_since.return_value = (0, ())
        laptop.start.return_value.poll.return_value = {"status": "running"}
        return Runtime(plan, None), laptop

    @patch("behavior_controllers.behaviors.voice_session.handler.LiveWorker")
    def test_browser_conversations_are_opt_in_and_isolated(self, worker):
        runtime, laptop = self.companion()
        with runtime:
            voice = runtime.by_name("voice_session").handler
            self.assertTrue(runtime.ready)
            laptop.latest.assert_not_called()
            worker.assert_not_called()
            laptop.read_since.return_value = (1, ())
            runtime.tick()
            runtime.tick()
            laptop.start.assert_called_once_with("stream_audio", {})
            tools = voice.tools
            self.assertIn("cheer", tools.command_names)
            self.assertIn("Microduck", session_start(tools, 24000)["session"]["instructions"])
            laptop.read_since.return_value = (0, ())
            runtime.tick()
            self.assertIsNone(voice.tools)
            worker.return_value.close.assert_called_once()
            laptop.start.return_value.cancel.assert_called_once()
            laptop.read_since.return_value = (3, ())
            runtime.tick()
            self.assertIsNot(voice.tools, tools)
            self.assertEqual(worker.call_count, 2)

    @patch("behavior_controllers.behaviors.voice_session.handler.LiveWorker")
    def test_missing_key_does_not_disable_manual_controls_or_retry_until_disconnect(self, worker):
        runtime, laptop = self.companion()
        worker.return_value.start.side_effect = ValueError("Missing key")
        with runtime:
            laptop.read_since.return_value = (1, ())
            with self.assertLogs(level="WARNING"):
                runtime.tick()
            runtime.tick()
            worker.assert_called_once()
            self.assertTrue(runtime.can_trigger_actions)
            laptop.read_since.return_value = (0, ())
            runtime.tick()
            worker.return_value.start.side_effect = None
            laptop.read_since.return_value = (2, ())
            runtime.tick()
            self.assertEqual(worker.call_count, 2)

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
            "policy": "walk", "head": [0] * 4, "move": {}, "odom": {}, "loop": {},
            "safety": {"fallen": False, "limp": False, "picked_up": False},
        }
        return DuckProvider(connection=lambda: nullcontext(lambda: robot))

    def test_inventory_matches_offline_profile(self):
        plan, _ = build(PROFILES / "microduck/sim.yaml", robot_port=None)
        self.assertEqual(plan.manifests["duck"], self.make_provider().describe())

    def test_companion_inventory(self):
        from microduck_adapter.audio import BrowserAudio

        plan, _ = build(PROFILES / "microduck/companion.yaml", robot_port=None)
        self.assertEqual(plan.manifests, {"duck": self.make_provider().describe(),
                                         "laptop": BrowserAudio().describe()})
