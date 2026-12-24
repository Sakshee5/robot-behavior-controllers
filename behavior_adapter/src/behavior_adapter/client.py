"""Controller-side providers for a same-machine robot service."""
import socket
from contextlib import contextmanager
from threading import Lock
from time import monotonic

import numpy as np

from . import schemas
from .manifest import close_timeout
from .wire import MAX_REPLY, PROTOCOL, receive, send, supports_protocol


class Connection:
    def __init__(self, robot, file, config, sock):
        self.sock = sock
        self.config = config
        self.robot = robot
        self.file = file
        self.lock = Lock()
        self.close_timeout_s = 20

    def request(self, action, name=None, arrays=(), **fields):
        lifecycle = action in ("set_rest", "open", "close")
        with self.lock:
            try:
                if lifecycle:
                    self.sock.settimeout(self.close_timeout_s if action == "close" else 20)
                send(self.file, {"protocol": PROTOCOL, "robot_id": self.robot, "config": self.config, "action": action, "name": name, **fields}, arrays)
                reply, buffers = receive(self.file, limit=MAX_REPLY)
            except (OSError, EOFError) as exc:
                self.file.close()
                self.sock.close()
                raise RuntimeError(f"{self.robot}: robot connection lost") from exc
            finally:
                if lifecycle and not self.file.closed:
                    self.sock.settimeout(3)
        if "error" in reply:
            if action == "latest" and reply.get("retryable"):
                raise BlockingIOError(f"{self.robot}: {reply['error']}")
            raise RuntimeError(f"{self.robot}: {reply['error']}")
        return reply, buffers

    def discover(self):
        reply, _ = self.request("describe")
        if not supports_protocol(reply.get("protocol")):
            raise RuntimeError("Unsupported adapter protocol")
        return reply


@contextmanager
def _connection(robot, port, config):
    with socket.create_connection(("127.0.0.1", port), timeout=3) as sock, sock.makefile("rwb") as file:
        yield Connection(robot, file, config, sock)


class RemoteOperation:
    def __init__(self, connection, reply):
        self.connection = connection
        self.key = reply["handle"]
        self.state = reply["state"]
        self._check_error()

    def _check_error(self):
        if self.state["status"] == "failed":
            raise RuntimeError(f"{self.connection.robot}: {self.state['error']}")

    def _update(self, action):
        if self.state["status"] == "running":
            reply, _ = self.connection.request(action, handle=self.key)
            self.state = reply["state"]

    def append(self, samples):
        data = np.asarray(samples, dtype="<f4")
        if data.ndim != 1 or not data.size:
            raise ValueError("Expected mono samples")
        self.connection.request("append", arrays=(data,), handle=self.key)

    def retarget(self, arguments):
        """Replace the destination of an active, retargetable operation."""
        if self.state["status"] != "running":
            raise ValueError("Inactive operation")
        self.connection.request("retarget", handle=self.key, arguments=arguments)

    def flush(self):
        self.connection.request("flush", handle=self.key)

    def finish(self):
        self.connection.request("finish", handle=self.key)

    def poll(self):
        self._update("poll")
        self._check_error()
        return self.state

    def cancel(self):
        if self.state["status"] == "running":
            self._update("cancel")
            self._check_error()


class RemoteSession:
    def __init__(self, connection, manifest):
        self.connection = connection
        self.manifest = manifest
        self._translated = {}

    def adopt_rest(self):
        reply, _ = self.connection.request("adopt_rest", self.manifest["provider"])
        return reply["asleep"]

    def set_rest(self, enabled):
        self.connection.request("set_rest", self.manifest["provider"], enabled=enabled)

    def read_since(self, stream, cursor):
        if not self.manifest["streams"].get(stream, {}).get("ordered"):
            raise ValueError("Unknown or unordered stream")
        reply, blocks = self.connection.request("read_since", stream, cursor=cursor)
        return reply["cursor"], tuple(blocks)

    def _local_timestamp(self, stream, before, reply):
        stamp = reply["timestamp"]
        server_time = reply.get("server_time")
        # A shared monotonic clock must put the server read inside the RPC.
        if server_time is None or before <= server_time <= monotonic():
            return stamp
        # Windows and WSL have different origins. Charge the entire round trip
        # to the sample so a delayed reply cannot make stale data look fresh.
        age = server_time - stamp
        if age < 0:
            raise ValueError("Sample timestamp is ahead of the provider clock")
        # A repeated camera frame must not look new because of RPC jitter.
        previous = self._translated.get(stream)
        if previous is not None and previous[0] == stamp:
            return previous[1]
        local = before - age
        self._translated[stream] = (stamp, local)
        return local

    def latest(self, stream):
        if stream not in self.manifest["streams"]:
            raise ValueError(f"Unknown stream {stream}")
        before = monotonic()
        reply, arrays = self.connection.request("latest", stream)
        stamp = self._local_timestamp(stream, before, reply)
        if "state" in reply:
            return stamp, reply["state"]
        payload = tuple(arrays) if reply.get("tuple") else arrays[0]
        return stamp, payload

    def start(self, name, arguments):
        if self.connection.file.closed or name not in self.manifest["operations"]:
            raise ValueError("Inactive or unknown operation")
        arguments = dict(arguments)
        schema = self.manifest["operations"][name]["input"]
        if schema in schemas.INPUT_IDS and schema != schemas.MONO_F32:
            # Reject unexpected uploads before serializing or sending any buffers.
            schemas.validate_arguments(schema, arguments)
        if schema == schemas.MONO_F32 and "samples" in arguments:
            arguments["samples"] = np.asarray(arguments["samples"], dtype="<f4")
        keys = [k for k, v in arguments.items() if isinstance(v, np.ndarray)]
        arrays = [arguments.pop(k) for k in keys]
        reply, _ = self.connection.request("start", name, arrays, arguments=arguments, array_keys=keys)
        return RemoteOperation(self.connection, reply)


class RemoteProvider:
    def __init__(self, robot, port, manifest, config):
        self.config = config
        self.robot = robot
        self.port = port
        self.manifest = manifest

    def describe(self):
        return self.manifest

    @contextmanager
    def open(self):
        with _connection(self.robot, self.port, self.config) as connection:
            if self.manifest not in connection.discover()["providers"]:
                raise RuntimeError("Robot inventory changed after discovery")
            connection.close_timeout_s = close_timeout(self.manifest)
            connection.request("open", self.manifest["provider"])
            try:
                yield RemoteSession(connection, self.manifest)
            finally:
                if not connection.file.closed:
                    connection.request("close")


def connect(robot, port=8764, *, config=None):
    """Discover providers in a running namespace without opening physical devices."""
    try:
        with _connection(robot, port, config) as connection:
            reply = connection.discover()
    except OSError as exc:
        raise RuntimeError(f"Cannot connect to {robot}/{config} at 127.0.0.1:{port}. Start the adapter service.") from exc
    return [RemoteProvider(robot, port, m, reply["config"]) for m in reply["providers"]]
