"""Exercise the shared behaviors with the optional arm adapter and no live devices."""

import json
from contextlib import contextmanager
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path
from time import monotonic, sleep
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from helpers import PROFILES, OfflineTestCase, detector, laptop_devices

from behavior_controllers.behaviors.voice_session.live import session_start
from behavior_controllers.deployment import build, plan_for, plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime


class RobotProfileTests(TestCase):
    def test_offline_robot_inventory_is_manual_and_arm_only(self):
        plan, factory = build(PROFILES / "so101/robot.yaml", robot_port=None)
        self.assertIsNone(factory)
        self.assertEqual(set(plan.providers), {"arm"})
        self.assertFalse(plan.sleep.enabled)
        self.assertFalse(plan.describe()["launch"])
        self.assertEqual(
            set(plan.entries), {"acknowledge", "curious", "droop", "excited", "neutral", "shy", "spin", "stand"}
        )


@skipUnless(find_spec("so101_sdk"), "Requires the SO-101 SDK")
class ArmTests(OfflineTestCase):
    def setUp(self):
        super().setUp()
        from so101_sdk import Arm
        from so101_sdk.adapter import ArmProvider

        self.now = 100.0
        self.wall = datetime(2026, 1, 1, 12).timestamp()
        self.arm = Arm(lambda: self.now)
        self.provider = ArmProvider(self.arm)

    def test_robot_waits_for_explicit_request_and_nods_once(self):
        deployment = profile(PROFILES / "so101/robot.yaml")
        plan, factory = plan_from_profile(deployment, [self.provider])
        with Runtime(plan, factory, clock=lambda: self.now) as rt:
            self.now += 900
            rt.tick()
            self.assertFalse(rt.active)
            self.assertFalse(rt.history)
            self.assertIsNone(self.arm.active)
            run = rt.start("acknowledge")
            self.assertEqual(self.arm.latest_state()[1]["motion"], "nod")
            self.now += 1
            rt.tick()
            self.assertEqual(rt.get(run["run_id"])["result"], {"cycles": 1})
            self.assertFalse(rt.active)

    def test_physical_gestures_can_finish_at_one_degree_per_update(self):
        from so101_sdk import Arm
        from so101_sdk.adapter import ArmProvider
        from so101_sdk.backends import Backend
        from so101_sdk.backends.simulation import RANGES, SimulatedFollower
        from so101_sdk.motions import NEUTRAL

        backend = Backend(SimulatedFollower(), RANGES, max_relative_target=1)
        backend.move(NEUTRAL)
        arm = Arm(lambda: self.now, backend=backend)
        deployment = profile(PROFILES / "so101/robot.yaml")
        plan, factory = plan_from_profile(deployment, [ArmProvider(arm)])
        with Runtime(plan, factory, clock=lambda: self.now) as rt:
            for name in ("spin", "droop", "excited"):
                with self.subTest(name=name):
                    run = rt.start(name)
                    for _ in range(1500):
                        self.now += 0.05
                        rt.tick()
                        if not rt.active:
                            break
                    receipt = rt.get(run["run_id"])
                    self.assertEqual(receipt["status"], "SUCCESS")
                    if name != "droop":
                        self.assertGreater(receipt["result"]["duration_s"], 20)
                    self.assertEqual(arm.latest_state()[1]["is_neutral"], name == "spin")

    def test_laptop_discovery_without_devices(self):
        from so101_sdk.adapter import load_profile

        providers = load_profile("so101/laptop", viewer_port=8766)
        deployment = profile(PROFILES / "so101/laptop.yaml")
        plan, _ = plan_from_profile(deployment, providers, model=Path(__file__))
        self.assertEqual(set(plan.entries), set(deployment.names))
        self.assertEqual(plan.state_stream, ("arm", "arm.state"))
        self.assertEqual(plan.entries["follow_object"].resources.required, {"arm.motion": "write"})
        self.assertNotIn("set_light", plan.entries)
        allowed = plan.describe()["behaviors"]["voice_session"]["communication"]["delegates"]
        self.assertIn("acknowledge", allowed)
        self.assertIn("spin", allowed)
        self.assertEqual(plan.entries["spin"].resources.required, {"arm.motion": "write"})
        self.assertIn("rest", allowed)
        self.assertTrue(plan.sleep.enabled)
        self.assertNotIn("set_light", allowed)
        self.assertNotIn("capture_frame", allowed)
        self.assertLessEqual(set(allowed), set(plan.entries))
        self.assertNotIn("lamp.motion", str(plan.describe()))
        self.assertEqual(set(plan.providers), {"arm", "laptop"})

    @contextmanager
    def laptop_runtime(self):
        from so101_sdk.adapter import LaptopProvider
        from so101_sdk.laptop import Laptop

        deployment = profile(PROFILES / "so101/laptop.yaml")
        self.laptop = Laptop(**laptop_devices(lambda: self.now))
        plan, _ = plan_from_profile(deployment, [self.provider, LaptopProvider(self.laptop)], model=Path(__file__))
        model = Mock()
        model.classify.return_value = ((), False)
        with patch("behavior_controllers.behaviors.detect_face.handler.DetectFace.model", return_value=model), \
                Runtime(plan, detector, clock=lambda: self.now, wall_clock=lambda: self.wall) as rt:
            yield rt, model

    def until(self, rt, mode):
        limit = monotonic() + 4
        while rt.rest.mode != mode and not rt.fault:
            self.assertLess(monotonic(), limit, (rt.rest.mode, rt.history))
            self.now += .02
            rt.tick()
            sleep(.002)
        if mode is not None:
            self.assertIsNone(rt.fault, rt.fault)

    def test_scheduled_sleep_skips_capture_and_wakes_both_providers(self):
        self.wall = datetime(2026, 1, 1, 1).timestamp()
        with self.laptop_runtime() as (rt, _):
            self.until(rt, "asleep")
            self.assertTrue(self.arm.resting and self.laptop.resting)
            self.assertFalse(self.arm.latest_state()[1]["is_neutral"])
            for device in (self.laptop.camera, self.laptop.microphone, self.laptop.speaker):
                device.open.assert_not_called()
            self.wall = datetime(2026, 1, 1, 7).timestamp()
            self.until(rt, "awake")
            self.assertFalse(self.arm.resting or self.laptop.resting)
            self.assertTrue(self.arm.latest_state()[1]["is_neutral"])
            for name in ("detect_face", "detect_objects", "voice_session"):
                self.assertTrue(rt.by_name(name).handler.ready())

    def test_adopting_sleep_on_one_provider_suspends_the_other(self):
        self.arm.set_rest(True)
        with self.laptop_runtime() as (rt, _):
            self.until(rt, "asleep")
            self.assertTrue(self.laptop.resting)
            self.laptop.camera.open.assert_not_called()
            rt.rest.wake()
            self.until(rt, "awake")

    def test_nap_closes_devices_and_manual_wake_restarts_voice(self):
        with self.laptop_runtime() as (rt, _):
            voice = rt.by_name("voice_session").handler
            tools = voice.tools
            rt.start("rest", {"duration_s": 60})
            self.until(rt, "asleep")
            self.assertIsNone(voice.tools)
            for device in (self.laptop.camera, self.laptop.microphone, self.laptop.speaker):
                device.open.return_value.__exit__.assert_called_once()
            self.assertEqual(rt.start("curious")["reason"], "robot_resting")
            rt.rest.wake()
            self.until(rt, "awake")
            self.assertIsNot(voice.tools, tools)
            self.assertEqual(voice.tools.personality, "playful")
            self.assertEqual(self.laptop.camera.open.call_count, 2)

    def test_timed_nap_waits_for_fresh_camera_and_microphone(self):
        with self.laptop_runtime() as (rt, _):
            nap = rt.start("rest", {"duration_s": 60})
            self.until(rt, "asleep")
            objects = rt.by_name("detect_objects")
            microphone = self.laptop.microphone
            microphone.read_since.reset_mock()

            def read_since(cursor):
                if microphone.read_since.call_count == 1:
                    raise RuntimeError("No recent microphone samples")
                return 42, ()

            microphone.read_since.side_effect = read_since
            self.now += 60
            self.until(rt, "waking")
            # Deliver the first result after its frame has already expired.
            with patch.object(objects.handler, "_sample"):
                limit = monotonic() + 4
                while objects.paused:
                    self.assertLess(monotonic(), limit, rt.fault)
                    self.now += .02
                    rt.tick()
                    sleep(.002)
            objects.handler.tracks.update(self.now - 3, 1.5, [])
            rt.tick()
            self.assertIsNone(rt.fault)
            self.assertEqual(rt.rest.mode, "waking")
            # Voice connected and probed the microphone without waiting for
            # object detection. Both must recover before the nap can finish.
            microphone.read_since.assert_called_once_with(None)
            self.assertFalse(rt.by_name("voice_session").paused)
            objects.handler.tracks.update(self.now, 1.5, [])
            self.until(rt, "awake")
            self.assertEqual(rt.get(nap["run_id"])["status"], "SUCCESS")
            self.assertGreaterEqual(microphone.read_since.call_count, 2)
            self.assertTrue(all(call.args == (None,) for call in microphone.read_since.call_args_list))
            for name in ("detect_face", "detect_objects", "voice_session"):
                self.assertTrue(rt.ready_producer(name).ready())
                self.assertIn("wake_ready", rt.by_name(name).receipt()["events"])

    def test_failed_arm_suspend_still_closes_laptop(self):
        with self.laptop_runtime() as (rt, _), patch.object(self.arm, "set_rest", side_effect=RuntimeError("busy")):
            nap = rt.start("rest", {"duration_s": 60})
            self.until(rt, None)
            self.assertTrue(self.laptop.resting)
            self.assertIn("arm: busy", rt.get(nap["run_id"])["detail"])
            self.assertFalse(rt.ready)
            self.assertEqual(rt.rest.mode, "faulted")

    def test_failed_laptop_wake_returns_arm_to_rest(self):
        with self.laptop_runtime() as (rt, _):
            nap = rt.start("rest", {"duration_s": 60})
            self.until(rt, "asleep")
            original = self.laptop.set_rest

            def fail_wake(enabled):
                if not enabled:
                    raise RuntimeError("unavailable")
                original(enabled)

            with patch.object(self.laptop, "set_rest", side_effect=fail_wake):
                rt.rest.wake()
                self.until(rt, None)
            self.assertTrue(self.arm.resting and self.laptop.resting)
            self.assertIn("laptop: unavailable", rt.get(nap["run_id"])["detail"])
            self.assertFalse(rt.ready)
            self.assertTrue(rt.by_name("voice_session").paused)

    def test_failed_worker_restart_closes_reopened_devices(self):
        with self.laptop_runtime() as (rt, _):
            rt.start("rest", {"duration_s": 60})
            self.until(rt, "asleep")
            voice = rt.by_name("voice_session").handler
            with patch.object(voice, "start", side_effect=RuntimeError("voice unavailable")):
                rt.rest.wake()
                self.until(rt, None)
            self.assertTrue(self.arm.resting and self.laptop.resting)
            self.assertEqual(rt.rest.mode, "faulted")
            self.assertTrue(rt.by_name("detect_face").paused)

    def test_face_seen_while_waking_greets_only_after_nap_completes(self):
        with self.laptop_runtime() as (rt, model):
            nap = rt.start("rest", {"duration_s": 60})
            self.until(rt, "asleep")
            self.worker.connected.is_set.return_value = False
            self.now += 60
            self.until(rt, "waking")
            limit = monotonic() + 4
            while rt.by_name("voice_session").paused:
                self.assertIsNone(rt.fault)
                self.assertLess(monotonic(), limit)
                self.now += .02
                rt.tick()
                sleep(.002)

            face = rt.by_name("detect_face").handler
            face.close()
            model.classify.return_value = (((.75, .4, 1.5),), True)
            for delta in (.1, .6):
                self.now += delta
                face.process(model, self.now, None)
                rt.tick()
            self.assertEqual(rt.rest.mode, "waking")
            self.assertFalse(any(row["name"] == "greet_person" for row in rt.history.values()))
            self.assertNotIn("face_alert", rt.by_name("detect_face").receipt()["events"])

            self.worker.connected.is_set.return_value = True
            self.until(rt, "awake")
            self.assertEqual(rt.get(nap["run_id"])["status"], "SUCCESS")
            self.assertIsNone(rt.by_name("greet_person"))
            self.now += .2
            face.process(model, self.now, None)
            rt.tick()
            self.assertEqual(rt.by_name("greet_person").trigger, "event")

    def test_final_wake_tick_cannot_replay_alerts_or_commands(self):
        with self.laptop_runtime() as (rt, _):
            rt.start("rest", {"duration_s": 60})
            self.until(rt, "asleep")
            self.worker.connected.is_set.return_value = False
            rt.rest.wake()
            limit = monotonic() + 4
            detectors = ("detect_face", "detect_objects")
            while (rt.by_name("voice_session").paused
                   or not all(rt.by_name(name).handler.ready() for name in detectors)):
                self.assertIsNone(rt.fault)
                self.assertLess(monotonic(), limit)
                self.now += .02
                rt.tick()
                sleep(.002)

            self.assertEqual(rt.rest.mode, "waking")
            voice = rt.by_name("voice_session").handler
            self.assertFalse(voice.ctx.can_trigger_actions)
            rt.by_name("detect_face").handler.ctx.emit("face_alert")
            rt.by_name("detect_objects").handler.ctx.emit("object_alert", {"object": "book"})
            ticket = voice.ctx.request("neutral", {}, "early", requested=True)
            self.assertEqual(ticket.receipt()["detail"], "robot_resting")
            item = {"type": "function_call", "call_id": "early", "name": "run_behavior",
                    "arguments": json.dumps({"name": "spin", "arguments": {}})}
            voice.tools.observe({"delegation_id": "early", "event": {"type": "response.output_item.done", "item": item}})
            self.worker.connected.is_set.return_value = True
            self.assertEqual(rt.start("spin")["reason"], "robot_resting")
            rt.tick()
            self.assertTrue(voice.ctx.can_trigger_actions)
            voice.tools.observe({"delegation_id": "early", "event": {"type": "response.completed"}})
            rt.tick()
            self.assertFalse(any(r["trigger"] in ("event", "delegated") for r in rt.history.values()))
            self.assertFalse(any(r.trigger in ("event", "delegated") for r in rt.active.values()))
            self.assertNotIn("received:face_alert", rt.by_name("voice_session").receipt()["events"])
            self.assertEqual(rt.start("spin")["status"], "RUNNING")

    def test_face_encounter_greets_once_and_returns_to_neutral(self):
        with self.laptop_runtime() as (rt, model):
            face = rt.by_name("detect_face").handler
            face.close()
            objects = rt.by_name("detect_objects").handler
            objects.close()
            voice = rt.by_name("voice_session").handler
            prompt = session_start(voice.tools, 24000)["session"]["instructions"]
            self.assertIn("SO-101", prompt)
            self.assertNotIn("lamp", prompt)
            model.classify.return_value = (((.75, .4, 1.5),), True)
            for delta in (.1, .6, .6):
                self.now += delta
                face.process(model, self.now, None)
                rt.tick()
            self.assertEqual(rt.by_name("greet_person").trigger, "event")
            notice = json.loads(voice.tools.replies.get_nowait()["content"])
            self.assertEqual(notice["event"], "face_alert")
            self.assertTrue(notice["speaker_available"])
            state = self.arm.latest_state()[1]
            self.assertEqual(state["motion"], "greet_image")
            self.assertGreater(state["joints_deg"]["shoulder_pan"], 0)
            self.now += 1.4
            objects.tracks.update(self.now, 1.5, [])
            face.process(model, self.now, None)
            rt.tick()
            self.assertIsNone(rt.fault)
            self.assertTrue(self.arm.latest_state()[1]["is_neutral"])
            self.assertIsNone(rt.by_name("greet_person"))
            self.assertEqual(sum(r["name"] == "greet_person" for r in rt.history.values()), 1)
            self.assertTrue(voice.tools.replies.empty())

    def test_spin_runs_once_and_restores_neutral(self):
        plan, factory = plan_for("so101", ["spin"], [self.provider])
        with Runtime(plan, factory, clock=lambda: self.now) as rt:
            run = rt.start("spin")
            self.assertEqual(self.arm.latest_state()[1]["motion"], "spin")
            self.now += 0.6
            rt.tick()
            self.assertAlmostEqual(self.arm.latest_state()[1]["joints_deg"]["shoulder_pan"], 54)
            self.assertAlmostEqual(self.arm.latest_state()[1]["joints_deg"]["wrist_roll"], 90)
            self.now += 7
            rt.tick()
            self.assertIsNone(rt.fault)
            self.assertEqual(rt.get(run["run_id"])["status"], "SUCCESS")
            self.assertTrue(self.arm.latest_state()[1]["is_neutral"])

    def test_motion_resets_idle_deadline(self):
        names = ["scheduler", "idle_motion", "curious"]
        plan, factory = plan_for("so101", names, [self.provider])
        with Runtime(plan, factory, clock=lambda: self.now) as rt:
            self.now += 59
            rt.start("curious")
            self.now += 2
            rt.tick()
            self.assertIsNone(rt.by_name("idle_motion"))
            self.now += 1
            rt.tick()
            self.now += 61
            rt.tick()
            self.assertEqual(self.arm.latest_state()[1]["motion"], "idle_shift")
