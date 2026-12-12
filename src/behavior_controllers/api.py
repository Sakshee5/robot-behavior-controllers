"""Loopback control API. A single event loop serializes commands and ticks."""
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from robot_lamp_sdk.adapter import viewer_model
from robot_lamp_sdk.body.lamp_model import LAMP_URDF

UI = Path(__file__).parent / "ui"
SIM = LAMP_URDF.parents[3] / "sim"
MOUNTS = {"/sim/": SIM / "viewer", "/robot/": LAMP_URDF.parent,
          "/vendor/three/": SIM / "node_modules/three",
          "/vendor/urdf-loader/": SIM / "node_modules/urdf-loader/src"}


class Server(HTTPServer):
    def __init__(self, runtime, port):
        self.runtime = runtime
        super().__init__(("127.0.0.1", port), Handler)

    def service_actions(self):
        self.runtime.tick()

    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(1)
        return conn, addr


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_data(self, data, mime="application/json", status=200):
        if mime == "application/json":
            data = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path).path
        rt = self.server.runtime
        if path == "/":
            return self.send_data((UI / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/v1/actions":
            return self.send_data(rt.plan.describe())
        if path == "/api/v1/model":
            return self.send_data(viewer_model())
        if path == "/api/v1/resources":
            return self.send_data(rt.board.snapshot())
        if path == "/api/v1/state":
            rt.tick()
            state = None
            if "lamp" in rt.sessions and "lamp.state" in rt.plan.manifests["lamp"]["streams"]:
                state = rt.sessions["lamp"].latest("lamp.state")[1]
            return self.send_data(dict(robot_id=rt.plan.robot, ready=rt.ready, fault=rt.fault,
                                       state=state, resources=rt.board.snapshot(),
                                       active=[r.receipt() for r in rt.active.values()]))
        if path.startswith("/api/v1/runs/"):
            try:
                return self.send_data(rt.get(path.split("/")[-1]))
            except KeyError:
                pass
        for prefix, root in MOUNTS.items():
            if path.startswith(prefix):
                file = (root / path[len(prefix):]).resolve()
                if file.is_relative_to(root.resolve()) and file.is_file():
                    return self.send_data(file.read_bytes(), mimetypes.guess_type(file)[0] or "application/octet-stream")
        self.send_data({"error": "Not found"}, status=404)

    def do_POST(self):
        if self.headers.get_content_type() != "application/json":
            return self.send_data({"error": "Expected JSON"}, status=415)
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self.send_data({"error": "Local requests only"}, status=403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 16384:
                raise ValueError("Invalid request size")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Expected JSON object")
            rt = self.server.runtime
            if self.path == "/api/v1/actions/run_behavior":
                receipt = rt.start(body["name"], body.get("arguments"))
            elif self.path == "/api/v1/actions/cancel_run":
                receipt = rt.cancel(body["run_id"])
            else:
                return self.send_data({"error": "Unknown action"}, status=404)
            self.send_data(receipt)
        except (TypeError, ValueError, KeyError) as exc:
            self.send_data({"error": str(exc)}, status=400)
        except RuntimeError as exc:
            self.send_data({"error": str(exc)}, status=503)


def serve(runtime, port):
    with Server(runtime, port) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever(poll_interval=.02)
