"""Loopback remote sessions. One connection owns one provider session and its handles."""
import logging
from collections import OrderedDict
from contextlib import ExitStack
from select import select
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Event
from time import monotonic

from . import schemas
from .manifest import inventory
from .wire import MAX_REPLY, PROTOCOL, receive, send, supports_protocol


class RobotServer(ThreadingTCPServer):
    def __init__(self, robot, providers, port=8764, *, config=None, open_session=None):
        self.robot = robot
        self.config = config
        manifests, self.providers, ports = inventory(robot, providers)
        self.manifests = list(manifests.values())
        self.streams = {name for name, (_, kind, _) in ports.items() if kind == "streams"}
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
                send(self.wfile, reply, buffers, limit=MAX_REPLY)
                if request.get("action") == "close":
                    return
        except (OSError, EOFError, ValueError, TypeError):
            return
        finally:
            if self.session is not None:
                self.close_session()

    def close_session(self):
        for handle, _ in self.running.values():
            try:
                handle.cancel()
            except Exception:
                logging.getLogger(__name__).exception("Operation cleanup failed on disconnect")
        self.running.clear()
        self.session = None
        self.stack.close()

    @staticmethod
    def poll_handle(handle, operation):
        # A device can fail between requests. Retain the error for its owner
        # without dropping the connection or cancelling unrelated operations.
        try:
            state = handle.poll()
            schemas.validate_state(operation, state)
            return state
        except Exception as exc:  # noqa: BLE001 - isolate failures to the operation
            error = str(exc) or type(exc).__name__
            try:
                handle.cancel()
            except Exception as cleanup:  # noqa: BLE001 - preserve both errors in the receipt
                error += f" (cleanup failed: {cleanup})"
            return {"status": "failed", "error": error}

    def reap(self):
        """Release native handles even if a client never polls them."""
        for key, (handle, operation) in tuple(self.running.items()):
            state = self.poll_handle(handle, operation)
            if state["status"] != "running":
                del self.running[key]
                self.finished[key] = state
                if len(self.finished) > self.receipt_limit:
                    self.finished.popitem(last=False)

    def dispatch(self, request, arrays):
        if not supports_protocol(request.get("protocol")):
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
            provider = self.server.providers[name]
            self.manifest = next(m for m in self.server.manifests if m["provider"] == name)
            self.session = self.stack.enter_context(self.server.open_session(provider))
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
            for block in blocks:
                schemas.validate_stream(self.manifest["streams"][name]["output"], block)
            return {"cursor": cursor}, blocks
        if action in ("append", "flush", "finish"):
            handle, operation = self.running.get(request["handle"], (None, {}))
            command = getattr(handle, action, None)
            if operation.get("output") != schemas.AUDIO_STREAM or not callable(command):
                raise ValueError("Unknown or inactive audio stream")
            if action == "append":
                if len(arrays) != 1:
                    raise ValueError("Expected one float32 audio buffer")
                schemas.validate_samples(arrays[0])
            elif arrays:
                raise ValueError("Unexpected audio buffer")
            command(*arrays)
            return {}, ()
        if action == "latest":
            try:
                stamp, payload = self.session.latest(name)
            except BlockingIOError as exc:
                return {"error": str(exc), "retryable": True}, ()
            timing = {"timestamp": stamp, "server_time": monotonic()}
            schemas.validate_stream(self.manifest["streams"][name]["output"], payload)
            if isinstance(payload, dict):
                return {**timing, "state": payload}, ()
            return {**timing, "tuple": isinstance(payload, tuple)}, payload if isinstance(payload, tuple) else (payload,)
        if action == "retarget":
            handle, operation = self.running.get(request["handle"], (None, {}))
            if arrays or operation.get("retargetable") is not True:
                raise ValueError("Expected an active retargetable operation")
            arguments = request["arguments"]
            schemas.validate_arguments(operation["input"], arguments)
            handle.retarget(arguments)
            return {}, ()
        if action == "start":
            arguments = request["arguments"]
            keys = request.get("array_keys", [])
            if (not isinstance(arguments, dict) or not isinstance(keys, list) or len(keys) != len(arrays)
                    or len(set(keys)) != len(keys) or arguments.keys() & set(keys)):
                raise ValueError("Invalid operation arguments")
            arguments.update(zip(keys, arrays))
            if name not in self.manifest["operations"]:
                raise ValueError("Unknown operation for provider")
            operation = self.manifest["operations"][name]
            schemas.validate_arguments(operation["input"], arguments)
            handle = self.session.start(name, arguments)
            if self.running and getattr(self.session, "background_poll", True):
                self.reap()
            self.sequence += 1
            key = self.sequence
            self.running[key] = handle, operation
        elif action in ("poll", "cancel"):
            key = request["handle"]
            if key in self.finished:
                return {"handle": key, "state": self.finished.pop(key)}, ()
            if key not in self.running:
                raise ValueError("Unknown or expired operation handle")
            handle, operation = self.running[key]
            if action == "cancel":
                handle.cancel()
        else:
            raise ValueError("Unknown robot command")
        state = self.poll_handle(handle, operation)
        if state["status"] != "running":
            del self.running[key]
        return {"handle": key, "state": state}, ()
