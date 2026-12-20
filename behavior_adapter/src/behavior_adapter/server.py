"""Loopback remote sessions. One connection owns one provider session and its handles."""
import logging
from collections import OrderedDict
from contextlib import ExitStack
from select import select
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Event

from .manifest import inventory
from .wire import MAX_REPLY, PROTOCOL, receive, send


class RobotServer(ThreadingTCPServer):
    def __init__(self, robot, providers, port=8764, *, config=None, open_session=None):
        self.robot = robot
        self.config = config
        entries = inventory(robot, providers)
        self.providers = {k: p for k, (p, _) in entries.items()}
        self.manifests = [m for _, m in entries.values()]
        self.streams = {s: p for p, m in entries.values() for s in m["streams"]}
        self.operations = {op: p for p, m in entries.values() for op in m["operations"]}
        self.open_session = open_session or (lambda provider: provider.open())
        self.closing = Event()
        super().__init__(("127.0.0.1", port), Handler)

    def server_close(self):
        self.closing.set()
        super().server_close()


class Handler(StreamRequestHandler):
    wbufsize = 65536
    timeout = 3
    receipt_limit = 128

    def handle(self):
        self.stack = ExitStack()
        self.session = None
        self.running = {}
        self.finished = OrderedDict()
        self.sequence = 0
        try:
            while not self.server.closing.is_set():
                if not select([self.request], [], [], .2)[0]:
                    if self.running and getattr(self.session, "background_poll", True):
                        self.reap()
                    continue
                request, arrays = receive(self.rfile)
                try:
                    reply, buffers = self.dispatch(request, arrays)
                except Exception as exc:  # noqa: BLE001 - report native SDK failures over RPC
                    reply, buffers = {"error": str(exc) or type(exc).__name__}, ()
                if request.get("action") == "start" and self.running and getattr(self.session, "background_poll", True):
                    self.reap()
                send(self.wfile, reply, buffers, limit=MAX_REPLY)
                if request.get("action") == "close":
                    return
        except (OSError, EOFError, ValueError, TypeError):
            return
        finally:
            self.close_session()

    def close_session(self):
        for handle in self.running.values():
            try:
                handle.cancel()
            except Exception:
                logging.getLogger(__name__).exception("Operation cleanup failed on disconnect")
        self.running.clear()
        self.stack.close()

    @staticmethod
    def poll_handle(handle):
        # A device can fail between requests. Retain the error for its owner
        # without dropping the connection or cancelling unrelated operations.
        try:
            return handle.poll()
        except Exception as exc:  # noqa: BLE001 - isolate failures to the operation
            error = str(exc) or type(exc).__name__
            try:
                handle.cancel()
            except Exception as cleanup:  # noqa: BLE001 - preserve both errors in the receipt
                error += f" (cleanup failed: {cleanup})"
            return {"status": "failed", "error": error}

    def reap(self):
        """Release native handles even if a client never polls them."""
        for key, handle in tuple(self.running.items()):
            state = self.poll_handle(handle)
            if state["status"] != "running":
                del self.running[key]
                self.finished[key] = state
                if len(self.finished) > self.receipt_limit:
                    self.finished.popitem(last=False)

    def dispatch(self, request, arrays):
        if request.get("protocol") != PROTOCOL:
            raise ValueError("Unsupported adapter protocol")
        if request.get("robot_id") != self.server.robot:
            raise ValueError("Robot namespace mismatch")
        if request.get("config") is not None and request["config"] != self.server.config:
            raise ValueError(f"Profile mismatch: serving {self.server.robot}/{self.server.config}, "
                             f"requested {self.server.robot}/{request['config']}")
        action = request["action"]
        if action == "describe":
            return {"protocol": PROTOCOL, "providers": self.server.manifests, "config": self.server.config}, ()
        name = request.get("name")
        if action == "open":
            if self.session is not None or name not in self.server.providers:
                raise ValueError("Invalid or already open provider")
            self.provider = self.server.providers[name]
            self.manifest = self.provider.describe()
            self.session = self.stack.enter_context(self.server.open_session(self.provider))
            return {}, ()
        if self.session is None:
            raise ValueError("Open a provider session first")
        if action == "close":
            self.close_session()
            return {}, ()
        if action in ("adopt_rest", "set_rest"):
            if not self.manifest.get("rest_control") or name != self.manifest["provider"]:
                raise ValueError("Rest control is unavailable for this provider")
            if action == "adopt_rest":
                return {"asleep": self.session.adopt_rest()}, ()
            self.session.set_rest(request["enabled"])
            return {}, ()
        if action in ("latest", "read_since") and name not in self.manifest["streams"]:
            raise ValueError("Unknown stream for provider")
        if action == "read_since":
            cursor, blocks = self.session.read_since(name, request["cursor"])
            return {"cursor": cursor}, blocks
        if action in ("append", "flush", "finish"):
            handle = self.running.get(request["handle"])
            command = getattr(handle, action, None)
            if not callable(command):
                raise ValueError("Unknown or inactive audio stream")
            if action == "append":
                if len(arrays) != 1 or arrays[0].dtype.str != "<f4":
                    raise ValueError("Expected one float32 audio buffer")
            elif arrays:
                raise ValueError("Unexpected audio buffer")
            command(*arrays)
            return {}, ()
        if action == "latest":
            stamp, payload = self.session.latest(name)
            if isinstance(payload, dict):
                return {"timestamp": stamp, "state": payload}, ()
            return {"timestamp": stamp, "tuple": isinstance(payload, tuple)}, payload if isinstance(payload, tuple) else (payload,)
        if action == "start":
            arguments = request["arguments"]
            keys = request.get("array_keys", [])
            if (not isinstance(arguments, dict) or not isinstance(keys, list) or len(keys) != len(arrays)
                    or len(set(keys)) != len(keys) or arguments.keys() & set(keys)):
                raise ValueError("Invalid operation arguments")
            arguments.update(zip(keys, arrays))
            if name not in self.manifest["operations"]:
                raise ValueError("Unknown operation for provider")
            handle = self.session.start(name, arguments)
            self.sequence += 1
            key = self.sequence
            self.running[key] = handle
        elif action in ("poll", "cancel"):
            key = request["handle"]
            if key in self.finished:
                return {"handle": key, "state": self.finished.pop(key)}, ()
            if key not in self.running:
                raise ValueError("Unknown or expired operation handle")
            handle = self.running[key]
            if action == "cancel":
                handle.cancel()
        else:
            raise ValueError("Unknown robot command")
        state = self.poll_handle(handle)
        if state["status"] != "running":
            del self.running[key]
        return {"handle": key, "state": state}, ()
