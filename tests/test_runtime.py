import json
import unittest
from dataclasses import replace
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch

from hardware_sdk import Microphone, RealSense, Speaker
from hardware_sdk.adapter import AudioAdapter, CameraAdapter
from hardware_sdk.adapter.service import server
from robot_lamp_sdk.adapter import LampAdapter

from behavior_controllers.__main__ import build
from behavior_controllers.api import Server
from behavior_controllers.behaviors import CATALOG
from behavior_controllers.behaviors.detect_objects.tracks import Box, ObjectTracks
from behavior_controllers.behaviors.schema.contract import Check
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.resolve import resolve


PROFILES = Path(__file__).resolve().parents[1] / "profiles"
TRACKING = PROFILES / "lamp_noodle/tracking.yaml"
GESTURES = PROFILES / "lamp_noodle/gestures.yaml"


class ProfileTests(unittest.TestCase):
    def test_hardware_streams_and_playback_resolve_without_opening_devices(self):
        providers = [
            CameraAdapter("lamp_test", source=RealSense(rgbd=True, pointcloud=True),
                          resources=["camera.rgb", "camera.rgbd", "camera.pointcloud"]),
            AudioAdapter("lamp_test", "audio.input", Microphone()),
            AudioAdapter("lamp_test", "audio.output", Speaker()),
        ]
        checks = (
            Check("streams", "camera.rgb", "bgr8.v1", access="read"),
            Check("streams", "camera.rgbd", "aligned-rgbd.v1", access="read"),
            Check("streams", "camera.pointcloud", "xyz-metres.v1", access="read"),
            Check("streams", "audio.input", "mono-f32.v1", access="read"),
            Check("operations", "audio.output", "empty.v1", "mono-f32.v1", "write"),
        )
        spec = replace(CATALOG["acknowledge"], name="desk", startup_dependency_checks=checks)
        entry = self.plan(["desk"], providers, {"desk": spec}).entries["desk"]
        self.assertEqual(entry.ports["camera.rgbd"], "camera")
        for check in checks:
            self.assertEqual(entry.claims[check.name], check.access)

    def test_shared_hardware_service(self):
        with server("lamp_noodle", [CameraAdapter.demo("lamp_noodle")], 0) as host:
            worker = Thread(target=host.serve_forever, args=(.01,))
            worker.start()
            port = host.server_address[1]
            try:
                with self.assertRaisesRegex(RuntimeError, "namespace mismatch"):
                    build(PROFILES / "lamp_pepper/tracking.yaml", hardware_port=port)
                with Runtime(*build(TRACKING, hardware_port=port)) as rt:
                    self.assertTrue(rt.ready)
                    self.assertEqual(rt.start("capture_frame")["result"]["mime_type"], "image/png")
                    self.assertIn("camera.rgb", rt.board.snapshot())
            finally:
                host.shutdown()
                worker.join()

    def plan(self, names, adapters=None, catalog=CATALOG):
        return resolve("lamp_test", names, catalog,
                       adapters or [LampAdapter("lamp_test"), CameraAdapter.demo("lamp_test")],
                       {"model": lambda c: True})

    def test_missing_dependencies(self):
        with self.assertRaisesRegex(ValueError, "follow_object -> detect_objects"):
            self.plan(["follow_object"])
        with self.assertRaisesRegex(ValueError, "camera.rgb"):
            self.plan(["detect_objects"], [LampAdapter("lamp_test")])
        with self.assertRaisesRegex(ValueError, "aim_light_at"):
            self.plan(["follow_object", "detect_objects"], [
                CameraAdapter.demo("lamp_test"), LampAdapter("lamp_test", calibration=None)])

    def test_inventory(self):
        lamp = LampAdapter("lamp_test")
        with self.assertRaisesRegex(ValueError, "robot ID"):
            self.plan(["acknowledge"], [LampAdapter("wrong")])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.plan(["acknowledge"], [lamp, lamp])
        manifest = lamp.describe()
        lamp.describe = lambda: manifest
        manifest["operations"]["nod"]["input"] = "other.v1"
        with self.assertRaisesRegex(ValueError, "incompatible schema"):
            self.plan(["acknowledge"], [lamp])
        manifest["resources"] = []
        with self.assertRaisesRegex(ValueError, "invalid claim"):
            self.plan(["acknowledge"], [lamp])

    def test_custom_check_and_cycle(self):
        a = replace(CATALOG["acknowledge"], name="custom",
                    startup_dependency_checks=(Check("custom", "present"),))
        plan = resolve("lamp_test", ["custom"], {"custom": a}, [], {"custom": lambda c: True})
        self.assertIn("custom", plan.describe()["behaviors"])
        loop = replace(CATALOG["detect_objects"],
                       startup_dependency_checks=(Check("ready", "detect_objects", "object-tracks.v1"),))
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            self.plan(["detect_objects"], catalog={"detect_objects": loop})

    def test_manifest_only_and_order_invariance(self):
        with patch.object(CameraAdapter, "open") as opened:
            a = self.plan(CATALOG)
            b = self.plan(reversed(list(CATALOG)))
            self.assertEqual(a.describe(), b.describe())
            json.dumps(a.describe())
            opened.assert_not_called()

    def test_gestures_never_opens_camera_or_moves(self):
        with patch.object(CameraAdapter, "open") as camera, patch("robot_lamp_sdk.lamp.Lamp.execute") as op:
            with Runtime(*build(GESTURES)) as rt:
                self.assertTrue(rt.ready)
                camera.assert_not_called()
                op.assert_not_called()

    def test_lock_is_per_robot(self):
        with Runtime(*build(TRACKING)):
            with self.assertRaisesRegex(RuntimeError, "profile_already_active"):
                with Runtime(*build(GESTURES)):
                    self.fail()
            with Runtime(*build(PROFILES / "lamp_pepper/tracking.yaml")) as other:
                self.assertTrue(other.ready)
        with Runtime(*build(GESTURES)):
            pass

    def test_empty_scene_is_ready(self):
        plan, _ = build(TRACKING)
        with Runtime(plan, lambda: Mock(detect=lambda frame: [])) as rt:
            self.assertTrue(rt.ready)
            failed = rt.start("follow_object", {"object": "mug"})
            self.assertEqual(failed["reason"], "target_unavailable")

    def test_startup_failure_closes_sessions_and_releases_lock(self):
        plan, factory = build(TRACKING)
        with self.assertRaisesRegex(RuntimeError, "bad model"):
            with Runtime(plan, Mock(side_effect=ValueError("bad model"))):
                self.fail()
        with Runtime(plan, factory):
            pass

    def test_bad_manifest_and_unknown_mode(self):
        lamp = LampAdapter("lamp_test")
        with patch.object(lamp, "describe", return_value={"version": 1}):
            with self.assertRaisesRegex(ValueError, "manifest"):
                self.plan(["acknowledge"], [lamp])
        bad = replace(CATALOG["acknowledge"], start="unknown")
        with self.assertRaisesRegex(ValueError, "start mode"):
            self.plan(["acknowledge"], catalog={"acknowledge": bad})

    def test_timeout(self):
        plan, factory = build(TRACKING)
        with patch.object(CATALOG["detect_objects"].handler, "_sample", lambda self: self.stop.wait(2)):
            entry = plan.entries["detect_objects"]
            entry.spec = replace(entry.spec, ready_timeout_s=.03)
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                with Runtime(plan, factory):
                    self.fail()
        with Runtime(*build(TRACKING)):
            pass


class RunTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.
        plan, model = build(TRACKING)
        plan.providers["lamp"].lamp.clock = lambda: self.now
        plan.providers["camera"].camera.clock = lambda: self.now
        self.rt = Runtime(plan, model, clock=lambda: self.now)
        self.enter_runtime()
        self.detector = self.rt.by_name("detect_objects").handler
        self.detector.stop.set()
        self.detector.thread.join()
        self.detector.tracks = ObjectTracks()
        self.mug = Box("mug", .3, .4, .2, .2)
        self.scene([self.mug])

    def enter_runtime(self):
        self.rt.__enter__()
        self.addCleanup(self.rt.close)

    def scene(self, boxes):
        self.detector.tracks.update(self.now, 1.5, boxes)

    def follow(self):
        return self.rt.start("follow_object", {"object": "mug"})

    def test_capture_and_loan(self):
        run = self.follow()["run_id"]
        self.assertEqual(self.follow()["run_id"], run)
        self.assertEqual(self.rt.start("capture_frame")["result"]["mime_type"], "image/png")
        self.assertEqual(len(self.rt.board.snapshot()["camera.session"]), 2)
        bad = self.rt.start("follow_object", {"object": "book"})
        self.assertEqual(bad["reason"], "target_unavailable")
        nod = self.rt.start("acknowledge")["run_id"]
        self.assertEqual(self.rt.board.snapshot()["lamp.motion"], {nod: "write"})
        self.assertEqual(self.rt.start("acknowledge")["reason"], "already_running")
        for _ in range(100):
            self.now += .1
            self.scene([self.mug])
            self.rt.tick()
        self.assertEqual(self.rt.get(nod)["result"]["cycles"], 3)
        self.assertEqual(self.rt.board.snapshot()["lamp.motion"], {run: "write"})
        self.assertIn("returned", self.rt.get(run)["events"])
        self.assertEqual(self.rt.cancel(run), self.rt.cancel(run))

    def test_hold_resume_and_loss(self):
        run = self.follow()["run_id"]
        self.now += .5
        self.rt.tick()
        self.assertNotIn("hold", self.rt.get(run)["events"])
        self.now += .01
        self.rt.tick()
        self.assertIn("hold", self.rt.get(run)["events"])
        self.scene([self.mug])
        self.rt.tick()
        self.assertIn("resume", self.rt.get(run)["events"])
        nod = self.rt.start("acknowledge")["run_id"]
        self.now += 1
        self.rt.tick()
        self.assertEqual(self.rt.get(run)["status"], "RUNNING")
        self.now += .01
        self.rt.tick()
        self.assertEqual(self.rt.get(run)["reason"], "target_lost")
        self.assertEqual(self.rt.board.snapshot()["lamp.motion"], {nod: "write"})
        self.rt.cancel(nod)
        self.assertFalse(self.rt.board.snapshot()["lamp.motion"])

    def test_stale_frame_release(self):
        camera = self.rt.sessions["camera"]
        stamp, frame = camera.latest("camera.rgb")
        self.now += .21
        with patch.object(camera, "latest", return_value=(stamp, frame)):
            self.assertEqual(self.rt.start("capture_frame")["reason"], "stale_frame")
        self.assertEqual(len(self.rt.board.snapshot()["camera.session"]), 1)

    def test_failed_borrower_start_restores_motion(self):
        run = self.follow()["run_id"]
        with patch.object(self.rt.sessions["lamp"], "start", side_effect=RuntimeError("driver")):
            self.assertEqual(self.rt.start("acknowledge")["reason"], "execution_failed")
        self.assertEqual(self.rt.board.snapshot()["lamp.motion"], {run: "write"})

    def test_detector_failure(self):
        run = self.follow()["run_id"]
        self.detector.error = RuntimeError("camera disconnected")
        self.rt.tick()
        self.assertFalse(self.rt.ready)
        self.assertEqual(self.rt.get(run)["reason"], "dependency_failed")


class HttpTests(unittest.TestCase):
    def test_browser_routes(self):
        with Runtime(*build(TRACKING)) as rt, Server(rt, 0) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
            thread.start()
            try:
                base = "http://127.0.0.1:" + str(server.server_port)
                for path in ["/", "/sim/scene.js", "/api/v1/actions", "/api/v1/state", "/api/v1/model"]:
                    with urlopen(base+path, timeout=3) as response:
                        self.assertTrue(response.read())
                req = Request(base+"/api/v1/actions/run_behavior",
                              b'{"name":"follow_object","arguments":{"object":"book"}}',
                              {"Content-Type": "application/json"})
                with urlopen(req, timeout=3) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.load(response)["reason"], "target_unavailable")
            finally:
                server.shutdown()
                thread.join()
