"""Elapsed and local clock tests with fake camera, microphone and speaker."""
import unittest
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

from behavior_controllers.deployment import plan_for
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.scheduling.reminders import Reminders
from behavior_controllers.scheduling.sleep import SleepWindow

from helpers import OfflineTestCase, local_plan


class ReminderTests(unittest.TestCase):
    def test_scheduler_reopens_the_existing_profile_store(self):
        plan, _ = plan_for("clock", ["scheduler", "set_reminder", "list_reminders"], [])
        plan.config = "office"
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with Runtime(plan, data_dir=root) as rt:
                row = rt.start("set_reminder", {"message": "Tea", "schedule": {"type": "once", "after_s": 900}})
                self.assertEqual(row["status"], "SUCCESS")
                self.assertTrue((root / "office.reminders.json").exists())
            with Runtime(plan, data_dir=root) as rt:
                self.assertEqual(rt.start("list_reminders")["result"]["reminders"], [row["result"]])

    def test_persistence_daily_and_sleep_policy(self):
        now = datetime(2026, 12, 14, 22, 59).timestamp()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "store.json"
            store = Reminders(lambda: now, path)
            for schedule in (dict(type="daily", time="23:00"), dict(type="interval", every_s=120),
                             dict(type="once", after_s=90)):
                store.create({"message": schedule["type"], "schedule": schedule})
            now += 300
            loaded = Reminders(lambda: now, path)
            self.assertEqual(loaded.advance(False), [])
            self.assertEqual([x["message"] for x in loaded.advance(True)], ["once"])
            remaining = Reminders(lambda: now, path).listing()
            self.assertEqual([x["message"] for x in remaining], ["interval", "daily"])
            self.assertIn("23:05:00", remaining[0]["next_due"])
            self.assertIn("2026-12-15T23:00:00", remaining[1]["next_due"])

    def test_sleep_window_validation(self):
        for bad in ({"start": "24:00"}, {"enabled": "yes"}, {"end": "23:00"}, {"inactivity_timeout_s": 0}):
            with self.assertRaises(ValueError):
                SleepWindow.parse(bad)


@unittest.skipUnless(find_spec("robot_lamp_sdk"), "Requires the lamp adapter")
class RestTests(OfflineTestCase):
    def make(self, hour=12, full=False, extra=()):
        self.now = 100.0
        self.wall = datetime(2026, 12, 14, hour).timestamp()
        names = None if full else [
            "scheduler", "rest", "droop", "neutral", "acknowledge",
            "set_reminder", "cancel_reminder", "list_reminders", *extra]
        plan, factory = local_plan(names=names, clock=lambda: self.now)
        plan.sleep = SleepWindow(enabled=True)
        self.robot = plan.providers["robot"].robot
        self.rt = Runtime(plan, factory, clock=lambda: self.now, wall_clock=lambda: self.wall)
        self.rt.__enter__()
        self.addCleanup(self.rt.close)

    def advance(self, seconds):
        self.now += seconds
        self.wall += seconds
        self.rt.tick()

    def until(self, mode):
        limit = monotonic() + 4
        while self.rt.rest.mode != mode:
            self.assertFalse(self.rt.fault, self.rt.fault)
            self.assertLess(monotonic(), limit, (self.rt.rest.mode, self.rt.history))
            self.advance(.02)
            sleep(.002)

    def test_nap_cancels_work_blocks_others_and_wakes(self):
        self.make()
        action = self.rt.start("acknowledge", {"cycles": 1})
        nap = self.rt.start("rest", {"duration_s": 900})
        self.until("asleep")
        self.assertEqual(self.rt.get(action["run_id"])["status"], "CANCELLED")
        self.assertFalse(self.robot.state()["is_neutral"])
        self.assertEqual(self.rt.start("acknowledge")["reason"], "robot_resting")
        self.advance(899)
        self.assertEqual(self.rt.rest.mode, "asleep")
        self.advance(1)
        self.until("awake")
        self.assertTrue(self.robot.state()["is_neutral"])
        self.assertEqual(self.rt.get(nap["run_id"])["status"], "SUCCESS")

    def test_early_wake_during_setup(self):
        self.make()
        nap = self.rt.start("rest", {"duration_s": 30})
        self.rt.cancel(nap["run_id"])
        self.until("awake")
        self.assertIsNone(self.robot.rest_owner)
        self.assertEqual(self.rt.get(nap["run_id"])["status"], "CANCELLED")
        self.advance(31)
        self.assertEqual(self.rt.rest.mode, "awake")

    def test_boot_asleep_and_restart_detectors(self):
        self.make(1, full=True)
        self.until("asleep")
        self.robot.camera.open.assert_not_called()
        self.rt.rest.wake()
        self.until("awake")
        self.assertTrue(self.rt.by_name("detect_objects").handler.ready())
        self.assertTrue(self.rt.by_name("detect_face").handler.ready())

    def test_reconnect_does_not_reopen_devices_until_wake(self):
        self.make()
        self.rt.start("rest", {"duration_s": 60})
        self.until("asleep")
        plan, factory = self.rt.plan, self.rt.model_factory
        self.rt.close()
        self.rt = Runtime(plan, factory, clock=lambda: self.now, wall_clock=lambda: self.wall)
        self.rt.__enter__()
        self.addCleanup(self.rt.close)
        self.until("asleep")
        self.assertIsNotNone(self.robot.rest_owner)
        self.rt.rest.wake()
        self.until("awake")

    def test_nap_crossing_bedtime_does_not_wake_sensors(self):
        self.make(22)
        self.advance(3595)
        self.rt.start("rest", {"duration_s": 30})
        self.until("asleep")
        owner = self.robot.rest_owner
        self.advance(31)
        self.assertEqual(self.rt.rest.run.handler.mode, "sleep")
        self.assertIs(self.robot.rest_owner, owner)
        self.assertEqual(self.rt.rest.mode, "asleep")

    def test_idle_at_bedtime_sleeps_immediately(self):
        self.make(22)
        self.advance(3000)
        self.rt.start("list_reminders")
        self.advance(599)
        self.assertEqual(self.rt.rest.mode, "awake")
        self.advance(1)
        self.until("asleep")

    def test_speech_before_and_after_bedtime_defers_sleep(self):
        self.make(22, extra=("voice_session",))
        speech = self.rt.by_name("voice_session").handler.tools.speech
        speech.set()
        self.advance(3540)  # 22:59
        self.advance(60)
        self.assertEqual(self.rt.rest.mode, "awake")
        speech.set()
        self.advance(120)  # 23:02
        self.advance(599)
        self.assertEqual(self.rt.rest.mode, "awake")
        self.advance(1)
        self.until("asleep")

    def test_bedtime_counts_elapsed_inactivity_before_window(self):
        self.make(22)
        self.advance(3300)  # 22:55
        self.rt.start("list_reminders")
        self.advance(299)
        self.assertIsNone(self.rt.sleep.override_until)
        self.advance(300)
        self.assertEqual(self.rt.rest.mode, "awake")
        self.assertIsNotNone(self.rt.sleep.override_until)
        self.advance(1)  # 23:05
        self.until("asleep")

    def test_active_request_keeps_lamp_awake_at_bedtime(self):
        self.make(22)
        self.advance(2940)  # 22:49
        action = self.rt.start("acknowledge", {"cycles": 3})
        self.advance(660)
        self.assertEqual(self.rt.rest.mode, "awake")
        self.rt.cancel(action["run_id"])
        self.advance(599)
        self.assertEqual(self.rt.rest.mode, "awake")
        self.advance(1)
        self.until("asleep")

    def test_manual_override_activity_then_morning(self):
        self.make(23)
        self.until("asleep")
        self.rt.rest.wake()
        self.until("awake")
        self.advance(590)
        self.rt.start("list_reminders")
        self.advance(599)
        self.assertEqual(self.rt.rest.mode, "awake")
        self.advance(2)
        self.until("asleep")
        self.wall = datetime(2026, 12, 15, 7).timestamp()
        self.until("awake")
        self.assertIsNone(self.rt.sleep.override_until)

    def test_reminders_and_optional_point(self):
        self.make(full=True)
        args = {"message": "Water", "schedule": {"type": "interval", "every_s": 1},
                "cue": {"type": "point_at_object", "object": "bottle"}}
        row = self.rt.start("set_reminder", args)["result"]
        self.assertEqual(self.rt.start("list_reminders")["result"]["reminders"], [row])
        self.wall += 1
        provider = self.rt.plan.providers["robot"]
        with patch.object(provider, "start", wraps=provider.start) as start:
            self.rt.tick()
            start.assert_any_call("look_at", {"x": .3, "y": .4, "aspect": 1.5})
        self.assertEqual(self.rt.notices[-1]["message"], "Water")
        point = self.rt.by_name("point_at_object")
        self.assertIsNotNone(point)
        self.assertFalse(point.requested)
        self.assertFalse(point.receipt()["requested"])
        self.rt.start("cancel_reminder", {"id": row["id"]})
        self.assertFalse(self.rt.ready_producer("scheduler").output.listing())
        self.rt.cancel(point.id)
        self.until_idle()

    def until_idle(self):
        for _ in range(30):
            self.advance(.1)
            sleep(.01)
            if not self.rt.by_name("point_at_object"):
                return
        self.fail("Point did not settle")
