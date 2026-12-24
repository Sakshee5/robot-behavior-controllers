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
        brain = Brain(dict(config, forget_s=1200, groups=config["groups"]), 0)
        first = brain.assess("wander", 0)[0]
        brain.active["test"] = "wander"
        brain.advance(11)
        brain.active.clear()
        self.assertAlmostEqual(brain.drives["energy"], 0.7)
        self.assertLess(brain.assess("wander", 11)[0], first)
        brain.advance(23)
        self.assertAlmostEqual(brain.drives["energy"], 0.8)
        self.assertLess(brain.assess("wander", 23)[0], first)
        brain.advance(2000)
        self.assertEqual(brain.boredom["wander"], 0)
        self.assertEqual(brain.drives["energy"], 1)

    def test_different_robot_can_run_without_voice_camera_or_state(self):
        activity = dict(profile(COMPANION).settings["autonomy"]["activities"]["wander"])
        del activity["drives"], activity["priority_at"]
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

    def scheduled_companion(self, target, after):
        fixture, _ = companion_fixture()
        deployment = profile(COMPANION)
        routine = {"behavior": target, "schedule": {"type": "once", "after_s": after}}
        deployment = replace(deployment, names=(*deployment.names, "scheduler"),
                             delegations=(*deployment.delegations, ("scheduler", "walk")),
                             settings={**deployment.settings, "scheduler": {"routines": [routine]}})
        return plan_from_profile(deployment, list(fixture.providers.values()))[0]

    def test_routines_require_profile_permission(self):
        with self.assertRaisesRegex(ValueError, "requires delegation"):
            self.scheduled_companion("sit", 5)

    def test_scheduled_action_wins_against_pending_or_running_autonomy(self):
        for deadline in (12, 14):
            with self.subTest(deadline=deadline):
                plan = self.scheduled_companion("walk", deadline)
                plan.robot = "routine_fixture"
                now = 0
                duck = plan.providers["duck"]
                duck.start.return_value.poll.return_value = {"status": "running"}
                plan.providers["camera"].latest.side_effect = lambda _: (now, {"seen": False})
                with patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker"), \
                        Runtime(plan, clock=lambda: now, wall_clock=lambda: now) as rt:
                    brain = rt.by_name("autonomy").handler.brain
                    brain.rng.seed(5 if deadline == 12 else 1)
                    now = 12
                    rt.tick()
                    if deadline == 14:
                        self.assertIsNotNone(rt.by_name("find_and_play_soccer"))
                    for i in range(6):
                        now = deadline + i / 10
                        rt.tick()
                    walk = rt.by_name("walk")
                    self.assertEqual(walk.authority, "automatic")
                    self.assertEqual(walk.origin["origin"], "scheduler")
                    self.assertFalse(brain.suppressed)
                    self.assertIsNone(rt.by_name("find_and_play_soccer"))
                    self.assertEqual([c.args[0] for c in duck.start.call_args_list],
                                     ["walk"] if deadline == 12 else ["wander", "walk"])

    def test_profile_errors_fail_before_launch(self):
        plan, _ = companion_fixture()
        deployment = profile(COMPANION)
        for change in ({"stop_energy": .8}, {"activities": {}},
                       {"effects": {"walk": {"on_success": {"missing_drive": 1}}}},
                       {"groups": {"play_soccer": ["find_ball"], "wander": ["find_ball"]}}):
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

    def test_visible_ball_wins_during_continuous_voice_activity(self):
        voice = self.rt.by_name("voice_session_live").handler
        self.seen = True
        self.brain.rng.seed(2)
        for _ in range(15):
            voice.tools.speech.set()
            self.tick()
        self.duck.start.assert_called_once_with("play_soccer", {})
        self.assertEqual(self.service.output["selection"], "priority")
        self.assertIn("playfulness", self.service.reason)
        self.assertEqual(len(self.service.history), 1)

    def test_curiosity_promotes_idle_wander_even_during_conversation(self):
        self.brain.drives["curiosity"] = .95
        self.brain.rng.seed(2)
        self.rt.sleep.last_activity = 11
        self.tick(12)
        self.tick()
        self.duck.start.assert_called_once_with("wander", {})
        self.assertIn("curiosity", self.service.reason)

    def test_playfulness_promotes_search_at_idle_but_respects_human_stop(self):
        self.brain.drives["playfulness"] = 1
        self.brain.rng.seed(2)
        self.tick(12)
        self.tick(count=3)
        goal = self.rt.by_name("find_and_play_soccer")
        self.assertEqual(goal.authority, "background")
        self.rt.cancel(goal.id, by="studio")
        self.tick(count=4)
        self.tick(13)
        self.assertIsNone(self.rt.by_name("find_and_play_soccer"))
        self.assertEqual(self.service.weights["find_and_play_soccer"], 0)

    def live_call(self, key, tool, **values):
        tools = self.rt.by_name("voice_session_live").handler.tools
        item = dict(type="function_call", name=tool, call_id=key, arguments=json.dumps(values))
        for kind, fields in (("created", {}), ("output_item.done", {"item": item}), ("completed", {})):
            tools.observe(dict(delegation_id=key, event=dict(type="response." + kind, **fields)))
        self.tick(count=3)
        while not tools.replies.empty():
            reply = tools.replies.get_nowait()
            if reply.get("item", {}).get("call_id") == key:
                return json.loads(reply["item"]["output"])
        self.fail("No tool response")

    def test_live_delegation_starts_wander_and_stops_studio_root_by_name(self):
        started = self.live_call("start", "run_behavior", name="wander")
        self.assertTrue(started["operation_active"])
        self.duck.start.assert_called_once_with("wander", {})
        self.live_call("stop", "cancel_run", run_id=started["run_id"])
        manual = self.rt.start("wander", source="studio")
        self.tick()
        result = self.live_call("stop-studio", "cancel_run", name="wander")
        self.assertEqual(result["run_id"], manual["run_id"])
        self.assertEqual(result["status"], "CANCELLED")
        self.assertIsNone(self.rt.by_name("wander"))
        self.handles[-1].cancel.assert_called_once()
        self.assertEqual(self.brain.suppressed["wander"]["by"], "voice_session_live")
        trace = self.rt.by_name("voice_session_live").receipt()["events"]
        self.assertIn("voice:Stop wander · cancelled", trace)

    def test_voice_and_studio_distinguish_queued_wander_from_active_motion(self):
        self.duck.latest.return_value = (0, {"policy": "sit"})
        result = self.live_call("seated", "run_behavior", name="wander")
        self.assertFalse(result["operation_active"])
        self.assertTrue(self.service.output["waiting"])
        self.assertEqual(self.service.current, "wander")
        self.duck.start.assert_not_called()
        self.duck.latest.return_value = (0, {"policy": "walk"})
        self.tick(count=3)
        self.assertFalse(self.service.output["waiting"])
        self.assertTrue(self.rt.get(result["run_id"])["operation_active"])

    def test_live_never_guesses_a_stop_target(self):
        manual = self.rt.start("wander", source="studio")
        for key, values in [("none", {}), ("absent", {"name": "walk"}),
                            ("conflict", {"name": "walk", "run_id": manual["run_id"]})]:
            self.assertEqual(self.live_call(key, "cancel_run", **values)["status"], "FAILED")
        self.assertIsNotNone(self.rt.by_name("wander"))

    def test_voice_stop_suppresses_the_whole_goal_until_expiry(self):
        self.sighting()
        voice = self.rt.by_name("voice_session_live").handler.ctx
        game = self.rt.by_name("play_soccer")
        voice.cancel_run(game.id, authority="explicit")
        self.tick(count=3)
        self.assertEqual(self.rt.get(game.id)["cancelled_by"], "voice_session_live")
        self.assertEqual(self.service.output["suppressions"], [
            dict(activity="play_soccer", by="voice_session_live", remaining_s=300)])
        self.seen = False
        self.tick(count=35)
        self.sighting()
        self.assertEqual(self.service.reason, "Stopped by a person")
        self.assertEqual(self.brain.assess("find_and_play_soccer", 299)[0], 0)
        self.brain.advance(301)
        self.assertFalse(self.brain.suppressed)
        self.assertGreater(self.brain.assess("find_and_play_soccer", 301)[0], 0)
        self.duck.start.assert_called_once()

    def test_studio_cancel_during_search_then_voice_override(self):
        goal = self.rt.start("find_and_play_soccer", source="studio")
        self.tick(count=3)
        child = self.rt.by_name("find_ball")
        self.assertEqual(child.authority, "explicit")
        self.assertEqual(child.origin["origin"], "studio")
        self.assertEqual(child.root_id, goal["run_id"])
        self.assertEqual(self.service.output["step"], "find_ball")
        self.rt.cancel(child.root_id, by="studio")
        self.tick(count=3)
        self.handles[0].cancel.assert_called_once()
        self.assertEqual(self.brain.suppressed["play_soccer"]["by"], "studio")
        self.sighting()
        self.duck.start.assert_called_once()
        voice = self.rt.by_name("voice_session_live").handler.ctx
        voice.request("find_and_play_soccer", {}, "play-again", authority="explicit")
        self.tick(count=12)
        self.assertFalse(self.brain.suppressed)
        self.assertEqual(self.service.output["origin"], "voice_session_live")
        self.assertEqual([c.args[0] for c in self.duck.start.call_args_list], ["wander", "play_soccer"])

    def test_spontaneous_search_hands_off_to_soccer_once(self):
        self.tick(12)
        self.tick(count=3)
        self.assertEqual(self.rt.by_name("find_ball").authority, "background")
        self.duck.start.assert_called_once_with("wander", {})
        self.sighting()
        self.tick(count=6)
        self.handles[0].cancel.assert_called_once()
        self.assertEqual([c.args[0] for c in self.duck.start.call_args_list], ["wander", "play_soccer"])
        self.assertEqual(self.service.current, "find_and_play_soccer")
        self.assertEqual(list(self.brain.active.values()), ["find_and_play_soccer"])
        self.assertIsNone(self.rt.by_name("play_soccer"))

    def test_search_timeout_stops_motion_without_starting_soccer(self):
        goal = self.rt.start("find_and_play_soccer")
        self.tick(count=4)
        self.tick(26)
        self.tick(count=4)
        self.assertEqual(self.rt.get(goal["run_id"])["status"], "FAILED")
        self.handles[0].cancel.assert_called_once()
        self.duck.start.assert_called_once()
        self.assertFalse(self.brain.active)
        self.assertLess(self.brain.drives["playfulness"], .5)

    def test_declined_sighting_cannot_be_retried_as_an_idle_search(self):
        self.brain.drives["playfulness"] = .3
        self.brain.rng.seed(2)
        self.sighting()
        self.brain.rng.seed(31)
        self.tick(12)
        self.tick(count=4)
        self.duck.start.assert_not_called()
        self.assertIn("search unavailable", self.service.reason)

    def test_voice_receives_facts_and_manual_motion_changes_drives(self):
        voice = self.rt.by_name("voice_session_live").handler
        with patch.object(voice.tools, "commentary") as notice:
            self.sighting()
            self.tick(count=3)
            started = [c.args[0] for c in notice.call_args_list if c.args[0].get("event") == "activity_started"]
            self.assertEqual(len(started), 1)
            self.assertEqual(started[0]["origin"], "autonomy")
            self.assertEqual(started[0]["speech"], "optional")
            self.assertIn("purple ball", started[0]["description"])
        self.rt.start("walk")
        self.tick(count=4)
        self.assertFalse(self.brain.suppressed)
        self.assertEqual(list(self.brain.active.values()), ["walk"])
        before = self.brain.drives["energy"]
        self.tick(2)
        self.assertAlmostEqual(before - self.brain.drives["energy"], .016)

    def test_rest_is_a_real_choice_and_one_sighting_only_gets_one_draw(self):
        self.brain.drives["playfulness"] = .3
        self.brain.rng.seed(2)
        self.sighting()
        self.tick(count=50)
        self.assertEqual(len(self.service.history), 1)
        self.assertIn("rest", self.service.reason)
        self.duck.start.assert_not_called()

    def test_fatigue_blocks_automatic_but_not_human_play(self):
        self.brain.drives["energy"] = .1
        self.sighting()
        self.duck.start.assert_not_called()
        self.assertEqual(self.service.reason, "Low energy")
        user = self.rt.start("play_soccer")
        self.tick(count=10)
        self.assertEqual(self.rt.get(user["run_id"])["status"], "RUNNING")
        self.assertEqual(self.service.output["authority"], "explicit")
        self.handles[-1].cancel.assert_not_called()

    def test_autonomous_game_ends_when_tired_then_respects_cooldown(self):
        self.sighting()
        self.assertTrue(self.rt.by_name("play_soccer").authority == "background")
        self.brain.drives["energy"] = .201
        self.tick(0.2, 2)
        self.assertIsNone(self.rt.by_name("play_soccer"))
        self.handles[0].cancel.assert_called_once()
        self.assertIn("low energy", self.service.reason)
        self.seen = False
        self.tick(count=34)
        self.brain.drives["energy"] = .9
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

    def test_optional_wander_pauses_drive_effects_then_resumes(self):
        self.rt.start("wander", source="studio")
        self.tick(count=3)
        self.assertEqual(list(self.brain.active.values()), ["wander"])
        self.rt.start("walk")
        self.tick(count=3)
        self.assertEqual(list(self.brain.active.values()), ["walk"])
        before = self.brain.drives["curiosity"]
        self.tick(1)
        self.assertGreater(self.brain.drives["curiosity"], before)
        self.rt.cancel(self.rt.by_name("walk").id)
        self.tick(count=3)
        self.assertEqual(list(self.brain.active.values()), ["wander"])
        self.assertFalse(self.brain.suppressed)

    def test_loan_pauses_soccer_and_does_not_apply_a_human_stop(self):
        self.sighting()
        game = self.rt.by_name("play_soccer")
        gesture = self.rt.start("nod", source="studio")
        self.tick(count=2)
        self.assertEqual(self.rt.get(game.id)["phase"], "SUSPENDED")
        self.assertNotIn(game.id, self.brain.active)
        self.rt.cancel(gesture["run_id"], by="studio")
        self.tick(count=4)
        self.assertEqual(self.brain.active.get(game.id), "play_soccer")
        self.assertFalse(self.brain.suppressed)

    def test_live_speech_respects_available_frames_and_preserves_the_tail(self):
        voice = self.rt.by_name("voice_session_live").handler
        self.tick()
        speaker = voice.operation
        # A six-second burst exceeds the real adapter's five-second capacity.
        voice.audio.play(bytes((24000 * 6 + 1) * 2))
        speaker.poll.return_value = dict(status="running", available_frames=0, queued_frames=120000)
        self.tick()
        speaker.append.assert_not_called()
        speaker.poll.return_value = dict(status="running", available_frames=321, queued_frames=0)
        self.tick()
        self.assertEqual(len(speaker.append.call_args.args[0]), 321)
        speaker.poll.return_value.update(available_frames=120000)
        self.tick(count=13)
        chunks = [c.args[0] for c in speaker.append.call_args_list]
        self.assertEqual(sum(map(len, chunks)), 24000 * 6)
        self.assertLessEqual(max(map(len, chunks)), 12000)
        self.assertTrue(self.rt.ready)

    def test_voice_command_wins_on_the_same_tick_as_an_idle_choice(self):
        self.brain.rng.seed(5)  # Would otherwise start a committed chirp.
        voice = self.rt.by_name("voice_session_live").handler.ctx
        voice.request("walk", {}, "walk-now", authority="explicit")
        self.tick(12)
        self.duck.start.assert_called_once_with("walk", {"direction": "forward", "duration_s": 3})
        self.tick()
        self.assertTrue(self.rt.by_name("walk").authority == "explicit")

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
        self.assertTrue(self.rt.by_name("play_soccer").authority == "explicit")
        self.assertEqual(self.rt.get(manual["run_id"])["status"], "RUNNING")
        self.handles[-1].cancel.assert_not_called()

    def test_wander_has_a_time_budget_and_cancellation_is_remembered(self):
        self.brain.rng.seed(3)
        self.tick(12)
        self.tick()
        self.assertTrue(self.rt.by_name("wander").authority == "background")
        self.tick(36)
        self.tick()
        self.handles[0].cancel.assert_called_once()
        self.assertIn("activity time elapsed", self.service.reason)
        self.assertGreater(self.brain.cooldown["wander"], self.now)

    def test_voice_suppresses_gestures_and_background_loan_returns(self):
        voice = self.rt.by_name("voice_session_live").handler
        voice.tools.speech.set()
        self.tick(11)
        self.brain.rng.seed(2)
        self.tick(2)
        self.duck.start.assert_not_called()
        self.assertEqual(self.service.weights["curious_chirp"], 0)
        self.assertGreater(self.service.weights["wander"], 0)
        self.brain.rng.seed(5)
        self.tick(12)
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
        self.assertEqual(state["origin"], "autonomy")
