"""End-to-end event dispatch through the saved soccer inventory, without devices."""

from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock

from behavior_controllers.deployment import build
from behavior_controllers.runtime.controller import Runtime

from helpers import PROFILES


class SoccerTests(TestCase):
    def setUp(self):
        plan, _ = build(PROFILES / "microduck/soccer.yaml", robot_port=None)
        plan.robot = "soccer_fixture"
        for key, manifest in plan.manifests.items():
            device = Mock(spec_set=["describe", "open", "latest", "start"])
            device.describe.return_value = manifest
            device.open.return_value = nullcontext(device)
            plan.providers[key] = device
        self.now = 0
        self.seen = False
        self.state = {"policy": "walk"}
        self.duck = plan.providers["duck"]
        self.duck.latest.side_effect = lambda _: (self.now, self.state)
        self.duck.start.return_value.poll.return_value = {"status": "running"}
        self.camera = plan.providers["camera"]
        self.camera.latest.side_effect = lambda _: (self.now, {"seen": self.seen})
        self.rt = Runtime(plan, clock=lambda: self.now)
        self.rt.__enter__()
        self.addCleanup(self.rt.close)

    def samples(self, seen, count):
        self.seen = seen
        for _ in range(count):
            self.now += .1
            self.rt.tick()

    def test_one_automatic_game_per_encounter(self):
        self.samples(True, 3)
        self.samples(False, 2)
        self.duck.start.assert_not_called()
        self.samples(True, 6)
        self.duck.start.assert_called_once_with("play_soccer", {})
        game = self.rt.by_name("play_soccer")
        self.assertEqual(game.receipt()["trigger_event"], "ball_detected")
        self.assertEqual(self.rt.start("walk")["reason"], "resource_busy")
        self.samples(False, 45)  # A search during play must not rearm the detector.
        self.rt.cancel(game.receipt()["run_id"])
        self.duck.start.return_value.cancel.assert_called_once()
        self.samples(True, 12)
        self.samples(False, 10)
        self.samples(True, 6)
        self.duck.start.assert_called_once()
        self.samples(False, 33)
        self.samples(True, 6)
        self.assertEqual(self.duck.start.call_count, 2)

    def test_cancel_in_kick_waits_for_balance_and_does_not_rearm_on_camera_loss(self):
        handle = self.duck.start.return_value
        handle.poll.return_value = {"status": "running", "committed": True}
        self.samples(True, 8)
        game = self.rt.by_name("play_soccer")
        self.assertEqual(self.rt.cancel(game.id)["phase"], "FINALIZING")
        handle.cancel.assert_not_called()
        handle.poll.return_value = {"status": "running"}
        self.samples(False, 10)
        handle.cancel.assert_called_once()
        self.assertIsNone(self.rt.by_name("play_soccer"))
        self.now += 4  # Missing camera time is not evidence of absence.
        self.samples(False, 10)
        self.samples(True, 8)
        self.duck.start.assert_called_once()

    def test_sitting_then_standing_and_stale_sightings(self):
        self.state["policy"] = "sit"
        self.samples(True, 10)
        self.duck.start.assert_not_called()
        self.state["policy"] = "walk"
        self.samples(True, 3)
        self.duck.start.assert_called_once()
        self.rt.cancel(self.rt.by_name("play_soccer").receipt()["run_id"])
        self.camera.latest.side_effect = None
        self.camera.latest.return_value = self.now, {"seen": True}
        self.now += 1
        self.assertEqual(self.rt.start("play_soccer")["reason"], "dependency_failed")
        self.duck.start.assert_called_once()

    def test_no_ball_blocks_manual_and_automatic_play(self):
        self.samples(False, 15)
        self.assertEqual(self.rt.start("play_soccer")["reason"], "ball_unavailable")
        self.duck.start.assert_not_called()
