"""Exercise the decision policy without network, audio or device clocks."""

import json
from contextlib import nullcontext
from dataclasses import replace
from threading import Thread
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.request import urlopen

from behavior_controllers.api import Server
from behavior_controllers.behaviors.autonomy.brain import Brain
from behavior_controllers.deployment import build, plan_for, plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime

from helpers import PROFILES
from test_microduck import COMPANION, companion_fixture


class PolicyTests(TestCase):
    def test_real_elapsed_time_and_boredom_change_relative_weight(self):
        config = profile(COMPANION).settings["autonomy"]
        brain = Brain(dict(config, recovery_s=120, forget_s=1200), 0)
        first = brain.assess("wander", 0)[0]
        brain.advance(11, "wander")
        self.assertAlmostEqual(brain.energy, 0.7)
        self.assertLess(brain.assess("wander", 11)[0], first)
        brain.advance(23)
        self.assertAlmostEqual(brain.energy, 0.8)
        self.assertLess(brain.assess("wander", 23)[0], first)
        brain.advance(2000)
        self.assertEqual(brain.boredom["wander"], 0)
        self.assertEqual(brain.energy, 1)

    def test_different_robot_can_run_without_voice_camera_or_state(self):
        activity = profile(COMPANION).settings["autonomy"]["activities"]["wander"]
        device = Mock()
        device.describe.return_value = {
            "version": 1, "robot_id": "cart", "provider": "body", "resources": ["motor"],
            "streams": {}, "operations": {"neutral": {
                "input": "empty.v1", "output": "playback.v1", "claims": {"motor": "write"}}}}
        device.open.return_value = nullcontext(device)
        device.start.return_value.poll.return_value = {"status": "running"}
        plan, _ = plan_for("cart", ["autonomy", "neutral"], [device],
                           settings={"autonomy": {"activities": {"neutral": activity}}},
                           delegations=[("autonomy", "neutral")])
        now = 0
        with Runtime(plan, clock=lambda: now) as rt:
            rt.by_name("autonomy").handler.brain.rng.seed(1)
            now = 13
            rt.tick()
            device.start.assert_called_once_with("neutral", {})

    def test_profile_errors_fail_before_launch(self):
        plan, _ = companion_fixture()
        deployment = profile(COMPANION)
        for change in ({"stop_energy": .8}, {"activities": {}}):
            settings = {**deployment.settings, "autonomy": {**deployment.settings["autonomy"], **change}}
            with self.assertRaisesRegex(ValueError, "[Aa]utonomy"):
                plan_from_profile(replace(deployment, settings=settings), list(plan.providers.values()))

    def test_trigger_redirection_is_local_to_companion(self):
        companion, _ = companion_fixture()
        demo, _ = build(PROFILES / "microduck/soccer.yaml", robot_port=None)
        def triggers(plan):
            return [t.kind for t in plan.entries["play_soccer"].spec.activation.triggers]
        self.assertEqual(triggers(companion), ["explicit"])
        self.assertEqual(triggers(demo), ["explicit", "event"])
        self.assertEqual(companion.entries["autonomy"].spec.communication.listens[0].event, "ball_detected")


class AutonomyTests(TestCase):
    def setUp(self):
        self.now = 0
        self.seen = False
        self.plan, self.laptop = companion_fixture(lambda: self.now)
        self.plan.robot = "autonomy_fixture"
        self.duck = self.plan.providers["duck"]
        self.plan.providers["camera"].latest.side_effect = lambda _: (self.now, {"seen": self.seen})
        self.handles = []

        def start(name, arguments):
            handle = Mock()
            handle.poll.return_value = {"status": "running"}
            self.handles.append(handle)
            return handle

        self.duck.start.side_effect = start
        self.enterContext(patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker"))
        self.rt = self.enterContext(Runtime(self.plan, clock=lambda: self.now))
        self.service = self.rt.by_name("autonomy").handler
        self.brain = self.service.brain
        self.brain.rng.seed(1)

    def tick(self, seconds=.1, count=1):
        for _ in range(count):
            self.now += seconds
            self.rt.tick()

    def sighting(self):
        self.seen = True
        self.tick(count=9)

    def test_rest_is_a_real_choice_and_one_sighting_only_gets_one_draw(self):
        self.brain.rng.seed(2)
        self.sighting()
        self.tick(count=50)
        self.assertEqual(len(self.service.history), 1)
        self.assertIn("rest", self.service.reason)
        self.duck.start.assert_not_called()

    def test_fatigue_blocks_automatic_but_not_human_play(self):
        self.brain.energy = .1
        self.sighting()
        self.duck.start.assert_not_called()
        self.assertEqual(self.service.reason, "Low energy")
        user = self.rt.start("play_soccer")
        self.tick(count=10)
        self.assertEqual(self.rt.get(user["run_id"])["status"], "RUNNING")
        self.assertFalse(self.service.output["autonomous"])
        self.handles[-1].cancel.assert_not_called()

    def test_autonomous_game_ends_when_tired_then_respects_cooldown(self):
        self.sighting()
        self.assertTrue(self.rt.by_name("play_soccer").background)
        self.brain.energy = .201
        self.tick(0.2, 2)
        self.assertIsNone(self.rt.by_name("play_soccer"))
        self.handles[0].cancel.assert_called_once()
        self.assertIn("low energy", self.service.reason)
        self.seen = False
        self.tick(count=34)
        self.brain.energy = .9
        self.sighting()
        self.assertEqual(self.service.reason, "Cooling down")
        self.duck.start.assert_called_once()

    def test_explicit_motion_interrupts_background_soccer(self):
        self.sighting()
        game = self.rt.by_name("play_soccer")
        walk = self.rt.start("walk")
        self.tick(count=3)
        self.assertEqual(self.rt.get(game.id)["reason"], "interrupted")
        self.assertEqual(self.rt.get(walk["run_id"])["phase"], "RUNNING")

    def test_voice_command_wins_on_the_same_tick_as_an_idle_choice(self):
        self.brain.rng.seed(5)  # Would otherwise start a committed chirp.
        voice = self.rt.by_name("voice_session_live").handler.ctx
        voice.request("walk", {}, "walk-now", requested=True)
        self.tick(12)
        self.duck.start.assert_called_once_with("walk", {"direction": "forward", "duration_s": 3})
        self.tick()
        self.assertTrue(self.rt.by_name("walk").requested)

    def test_studio_command_prevents_a_same_tick_gesture(self):
        self.brain.rng.seed(5)
        self.now = 12
        self.rt.start("walk")
        self.duck.start.assert_called_once_with("walk", {"direction": "forward", "duration_s": 3})

    def test_cancel_with_ball_in_view_and_cooldown_expired_stays_cancelled(self):
        self.sighting()
        self.rt.cancel(self.rt.by_name("play_soccer").id)
        self.tick(count=5)
        self.brain.cooldown["play_soccer"] = self.now
        self.tick(count=40)
        self.duck.start.assert_called_once()
        self.assertIsNone(self.rt.by_name("play_soccer"))

    def test_seated_duck_does_not_request_spontaneous_movement(self):
        self.duck.latest.return_value = (0, {"policy": "sit"})
        self.tick(15)
        self.sighting()
        self.duck.start.assert_not_called()
        self.assertIn("Waiting for the robot", self.service.reason)

    def test_same_name_transfer_never_stops_the_replacement(self):
        self.sighting()
        manual = self.rt.start("play_soccer")
        self.tick(count=4)
        self.tick(100)
        self.assertTrue(self.rt.by_name("play_soccer").requested)
        self.assertEqual(self.rt.get(manual["run_id"])["status"], "RUNNING")
        self.handles[-1].cancel.assert_not_called()

    def test_wander_has_a_time_budget_and_cancellation_is_remembered(self):
        self.tick(12)
        self.tick()
        self.assertTrue(self.rt.by_name("wander").background)
        self.tick(36)
        self.tick()
        self.handles[0].cancel.assert_called_once()
        self.assertIn("activity time elapsed", self.service.reason)
        self.assertGreater(self.brain.cooldown["wander"], self.now)

    def test_voice_suppresses_gestures_and_background_loan_returns(self):
        voice = self.rt.by_name("voice_session_live").handler
        voice.tools.speech.set()
        self.tick(11)
        self.tick(2)
        self.duck.start.assert_not_called()
        self.brain.rng.seed(5)
        self.tick(11)
        self.tick()
        self.assertEqual(self.service.current, "curious_chirp")
        self.assertFalse(voice.audio.enabled)
        self.rt.cancel(self.rt.by_name("curious_chirp").id)
        self.tick()
        self.assertTrue(voice.audio.enabled)

    def test_unavailable_state_stays_idle_without_faulting_voice(self):
        self.duck.latest.side_effect = RuntimeError("offline")
        self.tick(13)
        self.assertIn("fresh robot state", self.service.reason)
        self.assertTrue(self.rt.ready)
        self.duck.start.assert_not_called()

    def test_studio_state_includes_snapshot_and_event_reason(self):
        self.sighting()
        with Server(self.rt, 0) as server:
            thread = Thread(target=server.handle_request, daemon=True)
            thread.start()
            with urlopen(f"http://127.0.0.1:{server.server_port}/api/v1/state?pose=0", timeout=3) as response:
                state = json.load(response)["autonomy"]
            thread.join(2)
        self.assertEqual(state["activity"], "play_soccer")
        self.assertEqual(state["history"][0]["stimulus"], "ball_detected")
        self.assertGreater(state["weights"]["play_soccer"], 0)
        self.assertTrue(state["autonomous"])
