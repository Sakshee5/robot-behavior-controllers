"""Loopback conformance checks without a robot SDK or controller."""
import socket
import unittest
from contextlib import contextmanager
from threading import Event, Thread
from unittest.mock import Mock

import numpy as np
from behavior_adapter.client import _connection
from behavior_adapter.wire import receive, send

from behavior_adapter import RobotServer, connect


class Provider:
    def __init__(self, name):
        self.name = name
        self.closed = Event()
        self.session = Mock()
        self.session.start.return_value.poll.return_value = {"status": "running"}

    def describe(self):
        return {"version": 1, "robot_id": "cart", "provider": self.name, "resources": [],
                "rest_control": True, "streams": {self.name + ".sample": {}},
                "operations": {self.name + ".go": {"input": "empty.v1"}}}

    @contextmanager
    def open(self):
        try:
            yield self.session
        finally:
            self.closed.set()


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = Provider("one"), Provider("two")
        host = RobotServer("cart", [self.a, self.b], 0, config="demo")
        worker = Thread(target=host.serve_forever, args=(.01,))
        worker.start()
        self.addCleanup(host.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(host.shutdown)
        self.port = host.server_address[1]

    def test_protocol_and_profile_checked_before_open(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=2) as sock, sock.makefile("rwb") as f:
            send(f, {"protocol": 99, "robot_id": "cart", "action": "describe"})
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
