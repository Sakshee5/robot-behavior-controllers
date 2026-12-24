"""Exercise the controller's wrist motor polling without physical hardware."""

from threading import Event
from time import monotonic
from unittest import TestCase
from unittest.mock import Mock, patch

from behavior_controllers.behaviors.helpers.aim_playback import AimPlayback
from behavior_controllers.behaviors.helpers.visual_aim import VisualAim


class AimPlaybackTests(TestCase):
    def test_controller_drives_the_motor_between_detections_and_cancels_before_returning(self):
        motor = Mock()
        moved = Event()

        def step():
            if motor.poll.call_count >= 2:
                moved.set()
            return {"status": "running"}

        motor.poll.side_effect = step
        ctx = Mock(clock=monotonic)
        ctx.interface.return_value = {
            "eye_in_hand": {"x": .5, "y": .5, "tolerance": .04},
            "retargetable": True, "poll_hz": 56,
        }
        ctx.start.return_value = motor
        handler = Mock(ctx=ctx, operation=None)
        aim = VisualAim.for_operation(ctx)
        aim.align(handler, monotonic(), {"x": .8, "y": .5, "aspect": 1.5})
        playback = handler.operation
        self.addCleanup(playback.cancel)
        self.assertTrue(moved.wait(1))
        playback.cancel()
        self.assertFalse(playback.worker.is_alive())
        motor.cancel.assert_called_once()

    def test_controller_silence_stops_and_holds(self):
        motor = Mock()
        motor.poll.return_value = {"status": "running"}
        playback = AimPlayback(motor, 56)
        playback.worker.join(1)
        self.assertFalse(playback.worker.is_alive())
        motor.cancel.assert_called_once()
        with self.assertRaisesRegex(TimeoutError, "stopped polling"):
            playback.poll()

    def test_failed_hold_propagates_to_the_resource_owner(self):
        motor = Mock()
        motor.poll.side_effect = RuntimeError("motor fault")
        motor.cancel.side_effect = RuntimeError("hold unconfirmed")
        playback = AimPlayback(motor, 56)
        playback.worker.join(1)
        with self.assertRaisesRegex(RuntimeError, "motor fault"):
            playback.poll()
        with self.assertRaisesRegex(RuntimeError, "hold unconfirmed"):
            playback.cancel()

    def test_updates_coalesce_and_stale_targets_do_not_reach_the_arm(self):
        now = 10.
        times = []
        motor = Mock()

        def wait(delay):
            nonlocal now
            now += delay
            playback.poll()
            return False

        def step():
            nonlocal now
            times.append(now)
            now += .004
            if len(times) == 2:
                playback.retarget({"x": .8}, now - .3)
            if len(times) == 4:
                return {"status": "completed"}
            return {"status": "running"}

        motor.poll.side_effect = step
        with (
            patch("behavior_controllers.behaviors.helpers.aim_playback.Thread"),
            patch("behavior_controllers.behaviors.helpers.aim_playback.monotonic", side_effect=lambda: now),
        ):
            playback = AimPlayback(motor, 56)
            playback.retarget({"x": .7}, now)
            playback.retarget({"x": .6}, now)
            with patch.object(playback.stop, "wait", side_effect=wait):
                playback._run()
            self.assertEqual(playback.poll()["status"], "completed")
        motor.retarget.assert_called_once_with({"x": .6})
        motor.cancel.assert_not_called()
        for a, b in zip(times, times[1:]):
            self.assertAlmostEqual(b - a, 1 / 56)
