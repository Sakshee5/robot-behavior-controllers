"""Loopback control API. A single event loop serializes commands and ticks."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import cv2

from behavior_adapter import schemas

from .explorer import render
from .schema.lifecycle import BehaviorFailure

UI = Path(__file__).parent / "ui"
STUDIO_ASSETS = {
    "/studio.css", "/studio.js", "/arguments.js", "/views.js", "/dom.js", "/fields.js",
    *(f"/components/{path.name}" for path in (UI / "components").glob("*.js")),
}


def studio_camera(runtime):
    """Use an adapter's own camera view when present, otherwise share its RGB stream."""
    if any(view["id"] == "camera" for view in runtime.plan.visualizations):
        return None
    for name, session in runtime.sessions.items():
        stream = runtime.plan.manifests[name]["streams"].get("camera.rgb")
        if stream and stream["output"] == schemas.BGR8 and set(stream["claims"].values()) == {"read"}:
            return session, stream
    return None


class Server(HTTPServer):
    # Browsers request Studio modules in parallel while the controller ticks between requests.
    request_queue_size = 16

    def __init__(self, runtime, port):
        self.runtime = runtime
        # A resolved profile is immutable for the lifetime of this server.
        self.catalog_id = uuid4().hex
        self.camera = studio_camera(runtime)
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

    def camera_frame(self):
        if not self.server.camera:
            return self.send_error(404)
        port = self.server.server_port
        if (self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}")
                or self.headers.get("X-Catalog-Id") != self.server.catalog_id
                or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"):
            return self.send_error(403)
        rt = self.server.runtime
        session, stream = self.server.camera
        if rt.can_trigger_actions and not any(
            "write" in rt.resources.owners.get(key, {}).values() for key in stream["claims"]
        ):
            try:
                stamp, frame = session.latest("camera.rgb")
                if 0 <= rt.clock() - stamp <= 1:
                    quality = 88 if stream.get("motion_resource") else 80
                    ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
                    if ok:
                        return self.send_data(jpeg.tobytes(), "image/jpeg")
            except (RuntimeError, ValueError, OSError, cv2.error):
                pass
        return self.send_data({"error": "Camera unavailable"}, status=503)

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
        url = urlsplit(self.path)
        path = url.path
        rt = self.server.runtime
        if path == "/":
            return self.send_data((UI / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/explorer":
            return self.send_data(render(rt.plan).encode(), "text/html; charset=utf-8")
        if path in STUDIO_ASSETS:
            mime = "text/css" if path.endswith(".css") else "text/javascript"
            return self.send_data((UI / path[1:]).read_bytes(), mime + "; charset=utf-8")
        if path == "/api/v1/actions":
            catalog = rt.plan.describe()
            return self.send_data(dict(catalog, catalog_id=self.server.catalog_id,
                                       camera_preview=self.server.camera is not None))
        if path == "/api/v1/camera.jpg":
            return self.camera_frame()
        if path == "/api/v1/resources":
            return self.send_data(rt.resources.snapshot())
        if path == "/api/v1/state":
            rt.tick()
            brain = rt.by_name("autonomy")
            try:
                status = rt.action_status(parse_qs(url.query).get("pose") != ["0"])
            except BehaviorFailure as exc:
                return self.send_data({"error": str(exc)}, status=503)
            return self.send_data(
                {
                    "robot_id": rt.plan.robot,
                    "catalog_id": self.server.catalog_id,
                    **status,
                    "mode": rt.rest.mode,
                    "rest_reason": rt.rest.run.rest_reason if rt.rest.run else None,
                    "sleep_enabled": rt.sleep.window.enabled,
                    "temporary_wake": rt.sleep.override_until is not None,
                    "reminder_notices": rt.notices,
                    **({"autonomy": brain.handler.output} if brain and brain.live and not brain.paused
                       and brain.spec.communication.provides == "autonomy.v1" else {}),
                    "resources": rt.resources.snapshot(),
                    "active": [r.receipt() for r in rt.active.values()],
                    "history": [
                        {
                            k: r[k]
                            for k in (
                                "name",
                                "reason",
                                "detail",
                                "category",
                                "run_id",
                                "status",
                                "origin",
                                "authority",
                                "cancelled_by",
                                "cancel_authority",
                                "parent_run_id",
                                "trigger",
                                "source_run_id",
                                "trigger_event",
                                "call_id",
                                "initiated_by",
                                "events",
                                "event_ms",
                                "started_at_unix",
                                "failure_phase",
                                "child_run_ids",
                                "resources",
                            )
                            if k in r
                        } | {"result_mime_type": r.get("result", {}).get("mime_type")}
                        for r in reversed(rt.history.values())
                    ][:12],
                }
            )
        if path.startswith("/api/v1/runs/"):
            try:
                return self.send_data(rt.get(path.split("/")[-1]))
            except KeyError:
                pass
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
            if self.headers.get("X-Catalog-Id", self.server.catalog_id) != self.server.catalog_id:
                return self.send_data({"error": "Controller changed. Review the current profile and retry."}, status=409)
            if not isinstance(body, dict):
                raise TypeError("Expected JSON object")
            rt = self.server.runtime
            source = "studio" if self.headers.get("X-Client") == "studio" else "api"
            if self.path == "/api/v1/actions/run_behavior":
                receipt = rt.start(body["name"], body.get("arguments"), source=source)
            elif self.path == "/api/v1/actions/activity":
                if rt.can_trigger_actions:
                    rt.sleep.activity()
                return self.send_data({})
            elif self.path == "/api/v1/actions/wake_up":
                receipt = rt.rest.wake()
            elif self.path == "/api/v1/actions/cancel_run":
                receipt = rt.cancel(body["run_id"], by=source)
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
        server.serve_forever(poll_interval=0.02)
