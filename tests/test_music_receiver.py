"""Exercise controller-owned and external receivers without launching Spotify."""

import os
import subprocess
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, Mock, call, patch

from behavior_controllers import __main__ as cli
from behavior_controllers.behaviors.helpers.music import provider
from behavior_controllers.behaviors.helpers.music.spotify import receiver
from behavior_controllers.behaviors.helpers.music.spotify.auth import SpotifyError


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
        with provider.manage_receiver():
            self.connect.return_value.send.assert_not_called()
        self.status.assert_not_called()
        self.launch.assert_not_called()

    def test_only_launches_after_explicit_not_running_status(self):
        for code in (0, 1, 3):
            with self.subTest(code=code), self.assertLogs(receiver.log, "WARNING"):
                self.status.return_value.returncode = code
                with provider.manage_receiver():
                    pass
        self.launch.assert_not_called()

    def test_starts_once_waits_for_socket_then_stops_on_exit(self):
        self.connect.side_effect = [SpotifyError("soloist_offline"), SpotifyError("soloist_offline"), MagicMock()]
        self.process.wait.side_effect = [subprocess.TimeoutExpired("soloist", .1), 0]
        with provider.manage_receiver():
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
        with self.assertRaisesRegex(RuntimeError, "adapter failed"), provider.manage_receiver():
            raise RuntimeError("adapter failed")
        self.process.terminate.assert_called_once()
        self.process.kill.assert_called_once()
        self.assertEqual(self.process.wait.call_count, 2)

    def test_early_exit_does_not_block_controller_or_signal_a_dead_child(self):
        self.process.wait.return_value = self.process.poll.return_value = 10
        with self.assertLogs(receiver.log, "WARNING") as logs, provider.manage_receiver():
            pass
        self.assertIn("code 10", logs.output[0])
        self.process.terminate.assert_not_called()

    def test_optional_setup_failures_leave_controller_usable(self):
        for error in (subprocess.TimeoutExpired("soloist", 3), PermissionError()):
            with self.subTest(error=error), self.assertLogs(receiver.log, "WARNING"):
                self.status.side_effect = error
                with provider.manage_receiver():
                    pass
        self.exe.unlink()
        with self.assertLogs(receiver.log, "WARNING"), provider.manage_receiver():
            pass
        self.launch.assert_not_called()


class ServerLifecycleTests(unittest.TestCase):
    def test_only_live_playback_profiles_manage_receiver_and_stop_runs_first(self):
        for command, names, managed in (
            ("serve", ["play_music", "search_music"], True),
            ("serve", ["search_music"], False),
            ("ready", ["play_music"], False),
            ("check", ["play_music"], False),
            ("export", ["play_music"], False),
        ):
            with self.subTest(command=command, names=names):
                self.check_lifetime(command, names, managed)

    def check_lifetime(self, command, names, managed):
        events = []

        @contextmanager
        def lifetime(name):
            events.append(f"open {name}")
            try:
                yield
            finally:
                events.append(f"close {name}")

        plan = Mock(robot="cart", entries=dict.fromkeys(names))
        plan.describe.return_value = {}
        with (
            patch("sys.argv", ["behaviors", command, "cart/office"]),
            patch("builtins.print"), patch.object(cli, "logging"), patch.object(cli, "load_dotenv"),
            patch.object(cli, "build", return_value=(plan, None)), patch.object(cli, "export_resolved"),
            patch.object(cli, "Runtime", return_value=lifetime("runtime")),
            patch.object(provider, "manage_receiver", return_value=lifetime("receiver")) as manager,
            patch("behavior_controllers.api.serve", side_effect=KeyboardInterrupt),
        ):
            cli.main()
        if managed:
            manager.assert_called_once_with()
            self.assertEqual(events, ["open receiver", "open runtime", "close runtime", "close receiver"])
        else:
            manager.assert_not_called()
