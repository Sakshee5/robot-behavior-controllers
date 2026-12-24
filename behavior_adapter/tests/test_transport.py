"""Loopback conformance checks without a robot SDK or controller."""
import io
import json
import socket
import unittest
from collections import OrderedDict
from contextlib import contextmanager, nullcontext, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import Mock, call, patch

import numpy as np
from behavior_adapter.client import RemoteSession, _connection
from behavior_adapter.server import Handler
from behavior_adapter.wire import receive, send

from behavior_adapter import (
    RobotServer,
    connect,
    load_manifest,
    schemas,
    write_manifest,
)


class Provider:
    def __init__(self, name, **options):
        self.name = name
        self.options = options
        self.closed = Event()
        self.session = Mock()
        self.session.start.return_value.poll.return_value = {"status": "running"}

    def describe(self):
        return {**self.options, "version": 1, "robot_id": "cart", "provider": self.name, "resources": [],
                "rest_control": True, "streams": {self.name + ".sample": {"output": "array.v1", "claims": {}}},
                "operations": {self.name + ".go": {"input": schemas.EMPTY, "output": "done.v1", "claims": {}}}}

    @contextmanager
    def open(self):
        try:
            yield self.session
        finally:
            self.closed.set()


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = Provider("one", close_timeout_s=90), Provider("two")
        host = RobotServer("cart", [self.a, self.b], 0, config="demo")
        worker = Thread(target=host.serve_forever, args=(.01,))
        worker.start()
        self.addCleanup(host.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(host.shutdown)
        self.port = host.server_address[1]

    def test_protocol_and_profile_checked_before_open(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=2) as sock, sock.makefile("rwb") as f:
            for version in (True, 1.0, "1", 99):
                send(f, {"protocol": version, "robot_id": "cart", "action": "describe"})
                self.assertIn("protocol", receive(f)[0]["error"])
        with self.assertRaisesRegex(RuntimeError, "Profile mismatch"):
            connect("cart", self.port, config="other")
        self.assertFalse(self.a.closed.is_set())

    def test_sessions_are_provider_scoped(self):
        one, two = connect("cart", self.port, config="demo")
        with one.open() as first, two.open() as second:
            first.set_rest(True)
            second.set_rest(False)
            self.a.session.set_rest.assert_called_once_with(True)
            self.b.session.set_rest.assert_called_once_with(False)
            with self.assertRaisesRegex(RuntimeError, "provider"):
                first.connection.request("start", "two.go", arguments={})
            self.b.session.start.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "provider"):
                first.connection.request("latest", "two.sample")
            self.b.session.latest.assert_not_called()
        self.assertTrue(self.a.closed.is_set())
        self.assertTrue(self.b.closed.is_set())

    def test_close_timeout_is_scoped_to_one_provider_and_only_to_close(self):
        one, two = connect("cart", self.port, config="demo")
        for provider, seconds in ((one, 90), (two, 20)):
            with self.subTest(seconds=seconds), _connection("cart", self.port, "demo") as channel:
                # Exercise the real RPCs while observing the client socket deadlines.
                with patch("behavior_adapter.client._connection", return_value=nullcontext(channel)), \
                        patch.object(channel, "sock", wraps=channel.sock) as sock:
                    with provider.open() as session:
                        session.set_rest(True)
                        self.assertEqual(channel.sock.gettimeout(), 3)
                    self.assertEqual(sock.settimeout.call_args_list, [
                        call(20), call(3), call(20), call(3), call(seconds), call(3),
                    ])

    def test_cancel_failure_reaches_the_owner_before_handoff(self):
        one, _ = connect("cart", self.port)
        handle = self.a.session.start.return_value
        handle.cancel.side_effect = [RuntimeError("hold not confirmed"), None]
        with one.open() as session:
            operation = session.start("one.go", {})
            with self.assertRaisesRegex(RuntimeError, "hold not confirmed"):
                operation.cancel()
            self.assertEqual(operation.state["status"], "running")

    def test_disconnect_cancels_only_this_clients_handles(self):
        _, two = connect("cart", self.port)
        with two.open() as other:
            other.start("two.go", {})
            with _connection("cart", self.port, "demo") as channel:
                channel.request("open", "one")
                channel.request("start", "one.go", arguments={})
                # Drop the transport without a close RPC.
            self.assertTrue(self.a.closed.wait(2))
            self.a.session.start.return_value.cancel.assert_called_once()
            self.b.session.start.return_value.cancel.assert_not_called()
        self.b.session.start.return_value.cancel.assert_called_once()

    def test_tuple_and_array_shapes_do_not_depend_on_stream_name(self):
        values = [np.arange(4, dtype=np.float32), np.zeros((2, 3, 3), dtype=np.uint8)]
        self.a.session.latest.side_effect = [(1.0, tuple(values)), (2.0, values[0])]
        one, _ = connect("cart", self.port)
        with one.open() as session:
            _, pair = session.latest("one.sample")
            for src, dest in zip(values, pair, strict=True):
                np.testing.assert_array_equal(src, dest)
                self.assertFalse(dest.flags.writeable)
            np.testing.assert_array_equal(session.latest("one.sample")[1], values[0])

    def test_reconnecting_stream_preserves_the_session_and_real_errors(self):
        sample = np.zeros((2, 3, 3), dtype=np.uint8)
        self.a.session.latest.side_effect = [BlockingIOError("reconnecting"), (3., sample), RuntimeError("broken")]
        one, _ = connect("cart", self.port)
        with one.open() as session:
            with self.assertRaisesRegex(BlockingIOError, "reconnecting"):
                session.latest("one.sample")
            self.assertEqual(session.latest("one.sample")[0], 3.)
            with self.assertRaisesRegex(RuntimeError, "broken"):
                session.latest("one.sample")

    def test_latest_translates_clock_origins_without_refreshing_cached_frames(self):
        frame = np.zeros(1, dtype=np.float32)
        self.a.session.latest.side_effect = [(20.0, frame), (20.0, frame), (21.0, frame)]
        one, _ = connect("cart", self.port)
        with one.open() as session, patch("behavior_adapter.server.monotonic", side_effect=[20.1, 21.0, 21.1]), \
                patch("behavior_adapter.client.monotonic", side_effect=[1000.0, 1001.0, 1001.1]):
            first, _ = session.latest("one.sample")
            self.assertAlmostEqual(first, 999.9)
            self.assertEqual(session.latest("one.sample")[0], first)
            self.assertAlmostEqual(session.latest("one.sample")[0], 1001.0)

    def test_latest_preserves_pose_age_and_charges_transport_delay(self):
        connection = Mock()
        session = RemoteSession(connection, {"streams": {"base.pose": {}}})
        state = {"valid": True}
        connection.request.return_value = ({"server_time": 9000.0, "timestamp": 8999.3, "state": state}, ())
        with patch("behavior_adapter.client.monotonic", side_effect=[10.0, 10.1]):
            stamp, pose = session.latest("base.pose")
        self.assertEqual(pose, state)
        self.assertAlmostEqual(10.1 - stamp, .8)

    def test_latest_keeps_native_and_legacy_timestamps(self):
        connection = Mock()
        session = RemoteSession(connection, {"streams": {"base.pose": {}}})
        for timing in ({"server_time": 10.05}, {}):
            connection.request.return_value = ({"timestamp": 9.9, "state": {}, **timing}, ())
            with patch("behavior_adapter.client.monotonic", side_effect=[10.0, 10.1]):
                self.assertEqual(session.latest("base.pose")[0], 9.9)

    def test_discovery_and_rest_require_an_explicit_session_for_control(self):
        with _connection("cart", self.port, "demo") as channel:
            reply = channel.discover()
            self.assertEqual(set(reply), {"protocol", "config", "providers"})
            self.assertEqual(reply["providers"], [self.a.describe(), self.b.describe()])
            with self.assertRaisesRegex(RuntimeError, "Open a provider"):
                channel.request("adopt_rest", "one")
            channel.request("open", "one")
            for action in ("adopt_rest", "set_rest"):
                with self.assertRaisesRegex(RuntimeError, "provider"):
                    channel.request(action, enabled=True)

    def test_raw_client_cannot_bypass_input_validation(self):
        with _connection("cart", self.port, "demo") as channel:
            channel.request("open", "one")
            with self.assertRaisesRegex(RuntimeError, "Additional properties"):
                channel.request("start", "one.go", arguments={"unexpected": 1})
            self.a.session.start.assert_not_called()

    def test_invalid_result_cancels_handle(self):
        handle = Mock()
        handle.poll.return_value = {"status": "completed", "result": {"action": "nod"}}
        state = Handler.poll_handle(handle, {"output": schemas.PLAYBACK})
        self.assertEqual(state["status"], "failed")
        self.assertIn("duration_s", state["error"])
        handle.cancel.assert_called_once()

    def test_start_polls_the_new_handle_once(self):
        one, _ = connect("cart", self.port)
        with one.open() as session:
            session.start("one.go", {})
            self.a.session.start.return_value.poll.assert_called_once_with()

    def test_unpolled_operations_are_reaped_and_receipts_bounded(self):
        handler = Handler.__new__(Handler)
        handler.running = {}
        handler.finished = OrderedDict()
        handle = Mock()
        handle.poll.return_value = {"status": "completed"}
        for key in range(handler.receipt_limit + 10):
            handler.running[key] = handle, {"output": "done.v1"}
            handler.reap()
        self.assertFalse(handler.running)
        self.assertEqual(len(handler.finished), handler.receipt_limit)
        self.assertEqual(next(iter(handler.finished)), 10)
        self.assertEqual(handler.finished[key]["status"], "completed")


class ManifestTests(unittest.TestCase):
    def test_printed_and_saved_manifests_round_trip(self):
        provider = Provider("one")
        with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as output:
            path = Path(folder) / "check.json"
            write_manifest(None, "cart", "demo", [provider])
            write_manifest(path, "cart", "demo", [provider])
            self.assertEqual(output.getvalue(), path.read_text(encoding="utf8"))
            offline, = load_manifest(path, "cart", "demo")
            self.assertEqual(offline.describe(), provider.describe())
            data = json.loads(output.getvalue())
            path.write_text(json.dumps({**data, "protocol": True}), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "protocol"):
                load_manifest(path, "cart", "demo")
            data["providers"] = None
            path.write_text(json.dumps(data), encoding="utf8")
            with self.assertRaisesRegex(TypeError, "list of providers"):
                load_manifest(path, "cart", "demo")

    def test_service_and_export_reject_invalid_providers(self):
        bad = Mock()
        description = Provider("one").describe()
        for change, message in [
            ({"version": True}, "version"),
            ({"close_timeout_s": True}, "close_timeout_s"),
            ({"close_timeout_s": 19}, "close_timeout_s"),
            ({"close_timeout_s": 121}, "close_timeout_s"),
            ({"operations": {"move": {"input": schemas.IMAGE_POINT, "output": schemas.PLAYBACK,
                                      "claims": {}, "parameters": {}}}}, "cannot redefine"),
            ({"streams": {"sample": {"claims": {}}}}, "schema ID"),
            ({"streams": {"sample": {"output": "array.v1", "claims": {"unknown": "read"}}}}, "claim"),
        ]:
            bad.describe.return_value = {**description, **change}
            with self.subTest(change=change):
                with self.assertRaisesRegex(ValueError, message):
                    write_manifest(None, "cart", "demo", [bad])
                with self.assertRaisesRegex(ValueError, message), RobotServer("cart", [bad], 0):
                    self.fail("Service accepted an invalid manifest")
