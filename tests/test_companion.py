"""Test the companion through a local Studio server with fake devices and in-memory reminders."""

import json
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch
from urllib.request import urlopen

import numpy as np
from helpers import music_selection

from behavior_adapter import load_manifest
from behavior_controllers.api import Server
from behavior_controllers.behaviors.voice_session_live.live import session_start
from behavior_controllers.deployment import build, plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime

ROOT = Path(__file__).resolve().parents[1] / "profiles"
COMPANION = ROOT / "turtlebot3/companion.yaml"


class CompanionTests(unittest.TestCase):
    def test_profiles_require_search_and_an_accessible_speaker(self):
        for name in ("lamp_noodle/laptop", "so101/laptop", "turtlebot3/companion"):
            deployment = profile(ROOT / f"{name}.yaml")
            providers = load_manifest(ROOT / f"{name}.manifest.json", deployment.robot, deployment.config)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "play_music -> search_music"):
                without_search = replace(
                    deployment,
                    names=tuple(n for n in deployment.names if n != "search_music"),
                    delegations=tuple(d for d in deployment.delegations if d[1] != "search_music"),
                )
                plan_from_profile(without_search, providers, model=Path(__file__))
            loans = tuple(loan for loan in deployment.loans if loan.borrower != "play_music")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "play_music -> voice_session_live.*audio.output"):
                plan_from_profile(replace(deployment, loans=loans), providers, model=Path(__file__))

    def test_forms_follow_each_deployment(self):
        for name, gestures in (("turtlebot3/companion", False), ("lamp_noodle/laptop", True),
                               ("so101/laptop", True), ("turtlebot3/companion", False)):
            with self.subTest(name=name):
                plan, _ = build(ROOT / f"{name}.yaml", robot_port=None)
                for behavior, field in (("set_reminder", "cue"), ("play_music", "sway")):
                    args = plan.entries[behavior].spec.interface.arguments
                    self.assertEqual(field in args["properties"], gestures)
                    self.assertNotIn("x-requires-", json.dumps(args))

    def test_reminder_during_music_and_navigation(self):
        providers = {}
        for manifest in load_manifest(COMPANION.with_suffix(".manifest.json"), "turtlebot3", "companion"):
            # Neither TurtleBot provider implements the optional rest protocol.
            device = Mock(spec_set=["describe", "open", "latest", "read_since", "start"])
            device.describe.return_value = manifest.describe()
            device.open.return_value = nullcontext(device)
            device.start.return_value.poll.return_value = {"status": "running"}
            providers[manifest.describe()["provider"]] = device
        laptop = providers["laptop"]
        laptop.start.return_value.poll.return_value.update(
            rendered_frames=0, queued_frames=0, available_frames=24000)
        samples = np.zeros(480, dtype=np.float32)
        laptop.latest.return_value = (0.0, samples)
        laptop.read_since.return_value = (1, (samples,))
        plan, _ = plan_from_profile(profile(COMPANION), list(providers.values()))
        self.assertIsNone(plan.rest_controller)
        self.assertFalse(plan.sleep.enabled)
        plan.robot = "companion_fixture"
        wall = 1_800_000_000  # Avoid pre-1970 local time on Windows.
        with patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker"), \
                Runtime(plan, None, wall_clock=lambda: wall) as rt:
            voice = rt.by_name("voice_session_live")
            self.assertTrue(voice.handler.ctx.can_trigger_actions)
            tools = voice.handler.tools
            self.assertEqual(set(voice.handler.ctx.commands()), {
                "play_music", "search_music", "set_reminder", "list_reminders", "cancel_reminder",
                "remember_place", "list_places", "where_am_i", "go_to_place", "return_home",
                "visit_places", "patrol",
            })
            self.assertEqual(set(tools.definitions), {"run_behavior", "list_active_runs", "get_run", "cancel_run"})
            self.assertNotIn('"cue"', json.dumps(tools.definitions))
            self.assertNotIn('"sway"', json.dumps(tools.definitions))
            instructions = session_start(tools, 24000)["session"]["instructions"]
            self.assertIn("play_music", instructions)
            self.assertIn("set_reminder", instructions)
            self.assertNotIn("navigate_to", instructions)
            self.assertNotIn("point_at_object", instructions)
            self.assertIsNone(rt.ready_producer("scheduler").output.path)
            args = {"message": "Water", "schedule": {"type": "once", "after_s": 2}}
            invalid = rt.start("set_reminder", dict(args, cue={"type": "point_at_object", "object": "bottle"}))
            self.assertEqual(invalid["category"], "VALIDATION_FAILURE")
            tools.requests.put([{"name": "run_behavior", "call_id": "schedule", "arguments": json.dumps({
                "name": "set_reminder", "arguments": args,
            })}])
            for _ in range(3):
                rt.tick()
            self.assertEqual(rt.ready_producer("scheduler").output.listing()[0]["message"], "Water")
            motion = rt.start("navigate_to", {"x": -1, "y": -.5})
            tools.requests.put([{"name": "run_behavior", "call_id": "song", "arguments": json.dumps({
                "name": "play_music", "arguments": music_selection(self, rt),
            })}])
            for _ in range(3):
                rt.tick()
            music = rt.by_name("play_music")
            calls = laptop.read_since.call_count
            wall += 3
            rt.tick()
            with Server(rt, 0) as server:
                thread = Thread(target=server.handle_request, daemon=True)
                thread.start()
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/v1/state", timeout=3) as response:
                    state = json.load(response)
                thread.join(3)
            self.assertGreater(laptop.read_since.call_count, calls)
            self.assertEqual(state["resources"], {
                "audio.input": {voice.id: "read"},
                "base.pose": {rt.by_name("named_places").id: "read"},
                "audio.output": {music.id: "write"},
                "base.motion": {motion["run_id"]: "write"},
            })
            self.assertEqual(len(voice.handler.messages), 1)
            self.assertEqual(state["reminder_notices"][-1]["message"], "Water")
            tools.requests.put([{"name": "cancel_run", "call_id": "stop", "arguments": json.dumps({
                "run_id": music.id,
            })}])
            for _ in range(3):
                rt.tick()
            self.assertEqual(rt.get(music.id)["status"], "CANCELLED")
            self.assertEqual(rt.resources.snapshot()["audio.output"], {voice.id: "write"})
            self.assertEqual(rt.get(motion["run_id"])["status"], "RUNNING")
            replies = []
            while not tools.replies.empty():
                event = tools.replies.get_nowait()
                if event["type"] == "session.commentary.append":
                    content = json.loads(event["content"])
                    if content.get("event") == "reminder_due":
                        replies.append(content)
            self.assertEqual(replies, [{"event": "reminder_due", "message": "Water"}])
            self.assertFalse(rt.ready_producer("scheduler").output.listing())
        self.assertFalse(rt.can_trigger_actions)
