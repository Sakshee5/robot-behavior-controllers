"""Exercise controller-owned and external receivers without launching Spotify."""

import os
import subprocess
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, call, patch

from behavior_controllers.behaviors.helpers.music import spotify
from behavior_controllers.behaviors.helpers.music.spotify import receiver
from behavior_controllers.behaviors.helpers.music.spotify.auth import SpotifyError
from behavior_controllers.deployment import plan_for
from behavior_controllers.runtime.controller import Runtime


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name) / "user data"
        self.exe = Path(folder.name) / "soloist"
        self.exe.touch()
        self.replace(patch.dict(os.environ, {"SOLOIST_DATA_DIR": str(self.data)}))
        self.replace(patch.object(receiver, "EXECUTABLE", self.exe))
        self.connect = self.replace(patch.object(receiver, "connection"))
        self.connect.side_effect = SpotifyError("soloist_offline")
        self.status = self.replace(patch.object(subprocess, "run"))
        self.status.return_value.returncode = 2
        self.launch = self.replace(patch.object(subprocess, "Popen"))
        self.process = self.launch.return_value
        self.process.poll.return_value = None

    def replace(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_reuses_existing_socket_without_a_local_binary_or_pairing(self):
        self.exe.unlink()
        self.connect.side_effect = None
        with spotify.manage_receiver():
            self.connect.return_value.send.assert_not_called()
        self.status.assert_not_called()
        self.launch.assert_not_called()

    def test_only_launches_after_explicit_not_running_status(self):
        for code in (0, 1, 3):
            with self.subTest(code=code), self.assertLogs(receiver.log, "WARNING"):
                self.status.return_value.returncode = code
                with spotify.manage_receiver():
                    pass
        self.launch.assert_not_called()

    def test_starts_once_waits_for_socket_then_stops_on_exit(self):
        self.connect.side_effect = [SpotifyError("soloist_offline"), SpotifyError("soloist_offline"), MagicMock()]
        self.process.wait.side_effect = [subprocess.TimeoutExpired("soloist", .1), 0]
        with spotify.manage_receiver():
            self.process.terminate.assert_not_called()
            self.assertEqual(self.connect.call_count, 3)
        self.assertEqual(self.status.call_args.args[0], [str(self.exe), "ctl", "status", "--data-dir", str(self.data)])
        self.launch.assert_called_once()
        self.assertEqual(self.launch.call_args.args[0], [
            str(self.exe), "--device-name", "Behavior Controller", "--ws", "127.0.0.1:0",
            "--integrator-name", "behavior_controllers", "--data-dir", str(self.data),
        ])
        self.process.terminate.assert_called_once()
        self.process.kill.assert_not_called()
        self.assertEqual(self.process.wait.call_args_list[-1], call(timeout=3))

    def test_reaps_unresponsive_child_on_startup_failure(self):
        self.connect.side_effect = [SpotifyError("soloist_offline"), MagicMock()]
        self.process.wait.side_effect = [subprocess.TimeoutExpired("soloist", 3), 0]
        with self.assertRaisesRegex(RuntimeError, "adapter failed"), spotify.manage_receiver():
            raise RuntimeError("adapter failed")
        self.process.terminate.assert_called_once()
        self.process.kill.assert_called_once()
        self.assertEqual(self.process.wait.call_count, 2)

    def test_early_exit_does_not_block_controller_or_signal_a_dead_child(self):
        self.process.wait.return_value = self.process.poll.return_value = 10
        with self.assertLogs(receiver.log, "WARNING") as logs, spotify.manage_receiver():
            pass
        self.assertIn("code 10", logs.output[0])
        self.process.terminate.assert_not_called()

    def test_optional_setup_failures_leave_controller_usable(self):
        for error in (subprocess.TimeoutExpired("soloist", 3), PermissionError()):
            with self.subTest(error=error), self.assertLogs(receiver.log, "WARNING"):
                self.status.side_effect = error
                with spotify.manage_receiver():
                    pass
        self.exe.unlink()
        with self.assertLogs(receiver.log, "WARNING"), spotify.manage_receiver():
            pass
        self.launch.assert_not_called()


class ServiceLifecycleTests(unittest.TestCase):
    def test_receiver_belongs_to_the_launch_service(self):
        events = []

        @contextmanager
        def receiver_lifetime():
            events.append("open")
            try:
                yield
            finally:
                events.append("close")

        with patch.object(spotify, "manage_receiver", receiver_lifetime):
            with Runtime(*plan_for("fixture", ["search_music"], [])):
                self.assertEqual(events, [])
            with Runtime(*plan_for("fixture", ["music_session", "control_music"], [])) as rt:
                self.assertEqual(events, ["open"])
                self.assertIsNone(rt.ready_producer("music_session").output.current)
                self.assertEqual(rt.start("control_music", {"action": "pause"})["reason"], "music_not_playing")
            self.assertEqual(events, ["open", "close"])

    def test_controls_require_session_service(self):
        with self.assertRaisesRegex(ValueError, "control_music -> music_session"):
            plan_for("fixture", ["control_music"], [])
