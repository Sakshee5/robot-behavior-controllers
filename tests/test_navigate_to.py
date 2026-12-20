"""Exercise the exported navigation contract without ROS or a live adapter."""

import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from unittest.mock import Mock

from behavior_adapter import load_manifest
from behavior_controllers.deployment import plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime


class NavigationTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "profiles/turtlebot3/navigation.yaml"
        deployment = profile(path)
        manifest, = load_manifest(path.with_suffix(".manifest.json"), "turtlebot3", "navigation")
        self.device = Mock()
        self.device.describe.return_value = manifest.describe()
        self.device.open.return_value = nullcontext(self.device)
        self.handle = self.device.start.return_value
        self.handle.poll.return_value = {"status": "running"}
        plan, _ = plan_from_profile(deployment, [self.device])
        self.assertEqual(plan.entries["navigate_to"].resources.required, {"base.motion": "write"})
        # Give the fake runtime its own lock, even when Studio is running.
        plan.robot = "navigation_fixture"
        self.now = 0
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.runtime = stack.enter_context(Runtime(plan, None, clock=lambda: self.now))

    def test_form_validation_and_result(self):
        for bad in ({"x": 1}, {"x": True, "y": 2}, {"x": 1, "y": 0, "frame": "odom"}):
            run = self.runtime.start("navigate_to", bad)
            self.assertEqual(run["category"], "VALIDATION_FAILURE")
        self.device.start.assert_not_called()
        run = self.runtime.start("navigate_to", {"x": -1.5, "y": 0})
        self.device.start.assert_called_once_with("navigate_to", {"x": -1.5, "y": 0, "yaw": 0.0})
        self.handle.poll.return_value = {"status": "completed", "result": {}}
        self.runtime.tick()
        self.assertEqual(self.runtime.get(run["run_id"])["status"], "SUCCESS")

    def test_stop_then_retry_and_timeout(self):
        args = {"x": 1, "y": 1, "yaw": 1.57}
        run = self.runtime.start("navigate_to", args)
        self.assertEqual(self.runtime.start("navigate_to", args)["status"], "FAILED")
        self.device.start.assert_called_once_with("navigate_to", args)
        self.assertEqual(self.runtime.cancel(run["run_id"])["status"], "CANCELLED")
        self.handle.cancel.assert_called_once()
        retry = self.runtime.start("navigate_to", args)
        self.assertEqual(retry["status"], "RUNNING")
        self.now = 301
        self.runtime.tick()
        self.assertEqual(self.runtime.get(retry["run_id"])["reason"], "execution_timeout")
        self.assertEqual(self.handle.cancel.call_count, 2)
