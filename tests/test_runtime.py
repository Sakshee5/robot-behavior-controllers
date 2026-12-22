import json
import unittest
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from threading import Thread
from time import monotonic
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
from behavior_adapter import schemas

if find_spec("robot_lamp_sdk") is None:
    raise unittest.SkipTest("Lamp integration tests require the optional lamp adapter")

from robot_lamp_sdk import Calibration, Robot
from robot_lamp_sdk.adapter import RobotAdapter, load_profile
from robot_lamp_sdk.adapter.service import publish_viewer, server
from robot_lamp_sdk.audio import Microphone, Speaker
from robot_lamp_sdk.camera import Camera, RealSense

from behavior_controllers.adapters.discovery import visualizations
from behavior_controllers.api import Server, studio_camera
from behavior_controllers.behaviors import CATALOG
from behavior_controllers.behaviors.detect_objects.model import COCO_LABELS, Yolo26
from behavior_controllers.behaviors.detect_objects.tracks import Box, ObjectTracks
from behavior_controllers.deployment import build, plan_for, plan_from_profile
from behavior_controllers.profiles import Profile, profile
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.scheduling.sleep import SleepWindow
from behavior_controllers.schema.behavior import Activation, Presentation
from behavior_controllers.schema.dependencies import Dependencies, DependencyCheck
from behavior_controllers.schema.objects import TRACKABLE
from behavior_controllers.schema.triggers import (
    CHILD,
    EXPLICIT,
    LAUNCH,
    Trigger,
)

from helpers import LAPTOP, LaptopTestCase, OfflineTestCase, detector, local_plan, music_selection, robot_adapter


class ProfileTests(OfflineTestCase):
    def test_views_are_optional(self):
        self.assertEqual(visualizations({"robot": {}}), [])
        self.assertEqual(visualizations({"robot": {"visualizations": []}}), [])

    def test_visualization_descriptors_and_validation(self):
        image = {"id": "reference", "title": "Reference", "placement": "primary", "type": "image",
                 "url": "http://127.0.0.1:9000/reference.png"}
        embed = {"id": "preview", "title": "Preview", "placement": "secondary", "type": "embed",
                 "url": "http://127.0.0.1:9000/", "viewport": "preview"}
        self.assertEqual(visualizations({"a": {"visualizations": [image]}, "b": {"visualizations": [embed]}}),
                         [image, embed])
        for invalid in (
            None, [image, image], [embed, dict(embed, id="other")], [{}],
            [dict(image, url="javascript:alert(1)")], [dict(image, url="https://example.com/x")],
            [dict(image, url="http://example.com@127.0.0.1/")], [dict(image, type="script")],
            [dict(image, controls=["reset_view"])], [dict(embed, controls=["start"])],
            [dict(embed, placement="unsupported")],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                visualizations({"robot": {"visualizations": invalid}})

    def test_behavior_owns_its_presentation(self):
        lamp = robot_adapter("lamp_noodle")
        manifest = lamp.describe()
        manifest["operations"]["neutral"]["presentation"] = {"title": "Adapter title"}
        with patch.object(lamp, "describe", return_value=manifest):
            plan, _ = plan_for("lamp_noodle", ["neutral"], [lamp])
            self.assertIs(plan.entries["neutral"].spec, CATALOG["neutral"])
        invalid = replace(CATALOG["neutral"], presentation=Presentation(title=" "))
        with self.assertRaisesRegex(ValueError, "presentation"):
            self.plan(["neutral"], catalog={"neutral": invalid})

    def test_default_detector_and_model_override(self):
        robot = "lamp_noodle"
        providers = [robot_adapter(robot)]
        with patch.object(Path, "is_file", return_value=True), patch("behavior_controllers.behaviors.detect_objects.model.Yolo26") as load:
            for override in (None, Path("custom.onnx")):
                _, factory = plan_for(robot, ["detect_objects"], providers, model=override)
                factory()
                load.assert_called_once_with(override or Path("assets/models/yolo26x.onnx"),
                                             cpu_fallback=None if override else Path("assets/models/yolo26s.onnx"))
                load.reset_mock()

    def test_hardware_streams_and_playback_resolve_without_opening_devices(self):
        sdk = Robot(camera=RealSense(rgbd=True, pointcloud=True), microphone=Microphone(), speaker=Speaker())
        providers = [RobotAdapter("lamp_test", robot=sdk)]
        streams = (
            DependencyCheck("streams", "camera.rgb", schemas.BGR8, access="read"),
            DependencyCheck("streams", "camera.rgbd", schemas.ALIGNED_RGBD, access="read"),
            DependencyCheck("streams", "camera.pointcloud", schemas.XYZ_METRES, access="read"),
            DependencyCheck("streams", "audio.input", schemas.MONO_F32, access="read"),
        )
        clip = DependencyCheck("operations", "play_audio", schemas.EMPTY, schemas.MONO_F32, "write")
        spec = replace(
            CATALOG["acknowledge"],
            name="devices",
            dependencies=Dependencies(operations=(clip,), streams=streams),
        )
        entry = self.plan(["devices"], providers, {"devices": spec}).entries["devices"]
        self.assertEqual(entry.bindings["camera.rgbd"].provider, "robot")
        for check in streams:
            self.assertEqual(entry.resources.required[check.name], check.access)
        self.assertEqual(entry.resources.required["audio.output"], clip.access)

    def test_shared_camera_and_exclusive_dance_claims(self):
        plan, factory = local_plan()
        self.assertEqual(plan.entries["follow_object"].resources.required, {"camera.rgb": "read", "lamp.motion": "write"})
        robot = plan.providers["robot"].robot
        with Runtime(plan, factory) as rt:
            dance = rt.start("dance_gangnam")
            for resource in ("lamp.motion", "lamp.led", "audio.output"):
                self.assertEqual(rt.resources.snapshot()[resource], {dance["run_id"]: "write"})
            self.assertEqual(rt.start("acknowledge")["reason"], "resource_busy")
            rt.cancel(dance["run_id"])
            robot.speaker.play.return_value.cancel.assert_called_once()
            for resource in ("lamp.motion", "lamp.led"):
                self.assertFalse(rt.resources.snapshot()[resource])
            self.assertEqual(rt.resources.snapshot()["audio.output"], {rt.by_name("voice_session").id: "write"})

    def test_already_neutral_skips_reset_and_returns_the_dance_result(self):
        plan, model = local_plan(names=["dance_uptown_funk", "neutral"])
        robot = plan.providers["robot"].robot
        now = 100.
        robot.body.clock = lambda: now
        robot.speaker.play.return_value.poll.return_value = {"status": "completed"}
        with Runtime(plan, model, clock=lambda: now) as rt:
            with patch.object(robot, "start", wraps=robot.start) as start:
                run = rt.start("dance_uptown_funk")
                self.assertEqual(run["child_run_ids"], [])
                now += 10
                rt.tick()
                start.assert_called_once_with("dance_uptown_funk", {})
            final = rt.get(run["run_id"])
            self.assertEqual(final["status"], "SUCCESS")
            self.assertEqual(final["started_at_unix"], run["started_at_unix"])
            self.assertEqual(len(final["event_ms"]), len(final["events"]))
            self.assertEqual(final["event_ms"][-1], 10000)
            self.assertEqual(final["result"]["action"], "dance_uptown_funk")
            self.assertFalse(any(rt.resources.snapshot().values()))

    def test_cancelling_neutral_move_never_starts_the_dance(self):
        plan, model = local_plan(names=["dance_gangnam", "neutral", "acknowledge"])
        robot = plan.providers["robot"].robot
        now = 100.
        robot.body.clock = lambda: now
        with Runtime(plan, model, clock=lambda: now) as rt:
            now += robot.execute("stand")["duration_s"]
            run = rt.start("dance_gangnam")
            self.assertEqual(run["phase"], "PREPARING")
            child_id, = run["child_run_ids"]
            child = rt.get(child_id)
            self.assertEqual(child["name"], "neutral")
            self.assertEqual(child["parent_run_id"], run["run_id"])
            self.assertEqual(robot.state()["motion"], "neutral")
            self.assertEqual(rt.start("acknowledge")["reason"], "resource_busy")
            self.assertEqual(rt.cancel(run["run_id"])["status"], "CANCELLED")
            self.assertEqual(rt.get(child_id)["status"], "CANCELLED")
            now += 3
            rt.tick()
            self.assertIsNone(robot.state()["motion"])
            robot.speaker.play.assert_not_called()
            self.assertFalse(any(rt.resources.snapshot().values()))

    def test_dance_requires_verified_neutral_after_motion_completes(self):
        plan, model = local_plan(names=["dance_stayin_alive", "neutral"])
        robot = plan.providers["robot"].robot
        with Runtime(plan, model) as rt:
            with patch.object(rt.sessions["robot"], "latest", return_value=(0, {"is_neutral": False})):
                run = rt.start("dance_stayin_alive")
            self.assertEqual(run["reason"], "not_neutral")
            self.assertEqual(run["failure_phase"], "PREPARING")
            self.assertEqual(run["category"], "PRECONDITION_FAILURE")
            robot.speaker.play.assert_not_called()
            self.assertFalse(any(rt.resources.snapshot().values()))

    def test_laptop_dances_play_and_cancel_through_the_service(self):
        driver = MagicMock()

        def frame():
            return monotonic(), np.zeros((24, 32, 3), np.uint8)

        with patch.object(Camera, "open"), patch.object(Camera, "latest_frame", side_effect=frame), \
                patch.object(RealSense, "open"), patch.object(RealSense, "latest_frame", side_effect=frame), \
                patch.object(Microphone, "open"), patch.object(Microphone, "read_since", return_value=(1, ())), \
                patch.object(Microphone, "latest_block", side_effect=lambda: (monotonic(), np.zeros(960, np.float32))), \
                patch("robot_lamp_sdk.audio.speaker._driver", return_value=driver):
            name, providers = load_profile("lamp_noodle/laptop")
            robot = providers[0].robot
            now = monotonic()
            robot.body.clock = lambda: now
            with server(name, providers, 0, config="laptop") as host:
                worker = Thread(target=host.serve_forever, args=(.01,))
                worker.start()
                try:
                    plan, _ = build(LAPTOP, model=Path(__file__), robot_port=host.server_address[1])
                    plan.sleep = SleepWindow()
                    with Runtime(plan, detector) as rt:
                        for dance in ("dance_gangnam", "dance_stayin_alive", "dance_uptown_funk"):
                            with self.subTest(action=dance):
                                driver.reset_mock()
                                now += robot.execute("stand")["duration_s"]
                                run = rt.start(dance)
                                self.assertEqual(run["status"], "RUNNING")
                                self.assertEqual(robot.state()["motion"], "neutral")
                                self.assertIsNone(robot.state()["light_effect"])
                                driver.OutputStream.assert_not_called()
                                now += 3
                                self.assertTrue(robot.state()["is_neutral"])
                                rt.tick()
                                self.assertEqual(rt.get(run["child_run_ids"][0])["status"], "SUCCESS")
                                self.assertEqual(rt.get(run["run_id"])["phase"], "RUNNING")
                                driver.OutputStream.assert_called_once()
                                data = np.zeros((24000, 1), np.float32)
                                driver.OutputStream.call_args.kwargs["callback"](data, len(data), None, None)
                                self.assertTrue(np.any(data))
                                state = rt.sessions["robot"].latest("lamp.state")[1]
                                self.assertEqual(state["motion"], dance)
                                self.assertEqual(state["light_effect"], dance)
                                driver.OutputStream.return_value.abort.reset_mock()
                                rt.cancel(run["run_id"])
                                driver.OutputStream.return_value.abort.assert_called_once()
                                self.assertEqual(rt.resources.snapshot()["audio.output"],
                                                 {rt.by_name("voice_session").id: "write"})
                                rt.tick()
                finally:
                    host.shutdown()
                    worker.join()

    def test_unified_robot_service(self):
        providers = [robot_adapter("lamp_noodle")]
        with server("lamp_noodle", providers, 0, config="laptop") as host:
            publish_viewer(host, "http://127.0.0.1:9000/")
            worker = Thread(target=host.serve_forever, args=(.01,))
            worker.start()
            port = host.server_address[1]
            try:
                for path, robot, error in [("lamp_pepper/laptop", "lamp_pepper", "namespace mismatch"),
                                           ("lamp_noodle/other", "lamp_noodle", "Profile mismatch")]:
                    with (
                        patch("behavior_controllers.deployment.profile", return_value=Profile(robot, ("acknowledge",), config=Path(path).stem)),
                        self.assertRaisesRegex(RuntimeError, error),
                    ):
                        build(path, robot_port=port)
                plan, _ = build("lamp_noodle/laptop", robot_port=port, model=Path(__file__))
                plan.sleep = SleepWindow()
                self.assertEqual(plan.config, "laptop")
                self.assertEqual([v["id"] for v in plan.describe()["visualizations"]], ["simulator", "camera"])
                with Runtime(plan, detector) as rt:
                    self.assertIsNone(studio_camera(rt))  # The SDK supplies its own view with beam projection.
                    self.assertTrue(rt.ready)
                    self.assertEqual(rt.start("capture_frame")["result"]["mime_type"], "image/png")
                    self.assertIn("camera.rgb", rt.resources.snapshot())
                    run = rt.start("follow_object", {"object": "bottle"})
                    self.assertEqual(run["status"], "RUNNING")
                    self.assertEqual(rt.start("acknowledge")["status"], "RUNNING")
                    state = rt.sessions["robot"].latest("lamp.state")[1]
                    self.assertEqual(state["motion"], "nod")
                    self.assertEqual(rt.start("dance_gangnam")["reason"], "resource_busy")
                    self.assertEqual(rt.start("spin")["reason"], "resource_busy")
                    with self.assertRaisesRegex(ValueError, "Unavailable explicit behavior: idle_shift"):
                        rt.start("idle_shift")
            finally:
                host.shutdown()
                worker.join()

    def plan(self, names, adapters=None, catalog=CATALOG):
        return resolve("lamp_test", names, catalog,
                       adapters or [robot_adapter("lamp_test")],
                       {"model": lambda c: True})

    def test_missing_dependencies(self):
        with self.assertRaisesRegex(ValueError, "follow_object -> detect_objects"):
            self.plan(["follow_object"])
        with self.assertRaisesRegex(ValueError, "camera.rgb"):
            self.plan(["detect_objects"], [RobotAdapter("lamp_test")])
        with self.assertRaisesRegex(ValueError, "look_at"):
            self.plan(["follow_object", "detect_objects"], [
                robot_adapter("lamp_test", calibration=None)])

    def test_inventory(self):
        lamp = RobotAdapter("lamp_test")
        with self.assertRaisesRegex(ValueError, "robot ID"):
            self.plan(["acknowledge"], [RobotAdapter("wrong")])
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
        a = replace(
            CATALOG["acknowledge"],
            name="custom",
            dependencies=Dependencies(checks=(DependencyCheck("custom", "present"),)),
        )
        plan = resolve("lamp_test", ["custom"], {"custom": a}, [], {"custom": lambda c: True})
        self.assertIn("custom", plan.describe()["behaviors"])
        loop = replace(
            CATALOG["detect_objects"],
            dependencies=Dependencies(
                services=(DependencyCheck("ready", "detect_objects", "object-tracks.v1"),)
            ),
        )
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            self.plan(["detect_objects"], catalog={"detect_objects": loop})

    def test_manifest_only_and_order_invariance(self):
        with patch.object(RobotAdapter, "open") as opened:
            deployment = profile(LAPTOP)
            providers = [robot_adapter(deployment.robot)]
            a, _ = plan_from_profile(deployment, providers, model=Path(__file__))
            reverse = replace(deployment, names=tuple(reversed(deployment.names)))
            b, _ = plan_from_profile(reverse, providers, model=Path(__file__))
            self.assertCountEqual(a.entries, deployment.names)
            self.assertEqual(a.describe(), b.describe())
            json.dumps(a.describe())
            opened.assert_not_called()

    def test_dance_requires_neutral_in_the_profile(self):
        with self.assertRaisesRegex(ValueError, "Unavailable child neutral"):
            local_plan(names=["dance_gangnam"])

    def test_laptop_launches_voice_and_lends_the_speaker_on_request(self):
        plan, factory = local_plan()
        music = plan.entries["play_music"]
        self.assertEqual(music.resources.required, {"audio.output": "write"})
        self.assertEqual(music.resources.optional, {"sway": {"lamp.motion": "write"}})
        self.assertEqual(music.resources.borrows_from, {"voice_session": ["audio.output"]})
        self.assertFalse(plan.entries["search_music"].resources.required)
        speaker = plan.providers["robot"].robot.speaker
        with patch("behavior_controllers.behaviors.play_music.handler.Worker") as worker, Runtime(plan, factory) as rt:
            worker.assert_not_called()
            speaker.play.assert_not_called()
            speaker.stream.assert_called_once()
            self.worker.start.assert_called_once()
            voice = rt.by_name("voice_session")
            self.assertEqual(rt.resources.snapshot()["audio.input"], {voice.id: "read"})
            selection = music_selection(self, rt, worker)
            run = rt.start("play_music", selection)
            self.assertEqual(run["status"], "RUNNING", run)
            self.assertEqual(speaker.stream.call_count, 2)
            self.assertEqual(worker.call_args.args[1], selection["track_id"])
            self.assertEqual(rt.cancel(run["run_id"])["status"], "CANCELLED")

    def test_laptop_start_permissions(self):
        with Runtime(*local_plan()) as rt:
            from behavior_controllers.schema.triggers import on_event
            expected = {
                "neutral": (EXPLICIT, CHILD), "detect_objects": (LAUNCH,), "detect_face": (LAUNCH,),
                "scheduler": (LAUNCH,), "voice_session": (LAUNCH,),
                "idle_motion": (on_event("idle_motion_due", source="scheduler"),),
                "rest": (EXPLICIT, on_event("sleep_due", source="scheduler")),
                "droop": (EXPLICIT, CHILD),
                "greet_person": (EXPLICIT, on_event("face_alert", source="detect_face")),
                "follow_object": (EXPLICIT, on_event("object_alert", source="detect_objects")),
            }
            for name, entry in rt.plan.entries.items():
                with self.subTest(name=name):
                    self.assertEqual(entry.spec.activation.triggers, expected.get(name, (EXPLICIT,)))
            run = rt.start("neutral")
            self.assertIsNone(run["parent_run_id"])
            self.assertEqual(run["status"], "SUCCESS")

    def test_acknowledge_alone_never_opens_camera_or_moves_at_startup(self):
        plan, factory = local_plan(names=["acknowledge"])
        sdk = plan.providers["robot"].robot
        with patch.object(sdk, "start") as op, Runtime(plan, factory) as rt:
            self.assertTrue(rt.ready)
            sdk.camera.open.assert_not_called()
            sdk.speaker.open.assert_not_called()
            op.assert_not_called()

    def test_lock_is_per_robot(self):
        with Runtime(*local_plan()):
            with (
                self.assertRaisesRegex(RuntimeError, "profile_already_active"),
                Runtime(*local_plan(names=["acknowledge"])),
            ):
                self.fail()
            with Runtime(*local_plan("lamp_pepper")) as other:
                self.assertTrue(other.ready)
        with Runtime(*local_plan(names=["acknowledge"])):
            pass

    def test_empty_scene_is_ready(self):
        plan, _ = local_plan()
        with Runtime(plan, lambda: Mock(detect=lambda frame: [])) as rt:
            self.assertTrue(rt.ready)
            failed = rt.start("follow_object", {"object": "bottle"})
            self.assertEqual(failed["reason"], "target_unavailable")

    def test_startup_failure_closes_sessions_and_releases_lock(self):
        plan, factory = local_plan()
        with (
            self.assertRaisesRegex(RuntimeError, "bad model"),
            Runtime(plan, Mock(side_effect=ValueError("bad model"))),
        ):
            self.fail()
        with Runtime(plan, factory):
            pass

    def test_bad_manifest_and_unknown_mode(self):
        lamp = RobotAdapter("lamp_test")
        with (
            patch.object(lamp, "describe", return_value={"version": 1}),
            self.assertRaisesRegex(ValueError, "manifest"),
        ):
            self.plan(["acknowledge"], [lamp])
        bad = replace(CATALOG["acknowledge"], activation=Activation(triggers=(Trigger("unknown"),)))
        with self.assertRaisesRegex(ValueError, "trigger"):
            self.plan(["acknowledge"], catalog={"acknowledge": bad})

    def test_timeout(self):
        plan, factory = local_plan()
        with patch.object(CATALOG["detect_objects"].execution.handler, "_sample", lambda self: self.stop.wait(2)):
            entry = plan.entries["detect_objects"]
            entry.spec = replace(entry.spec, timeouts=replace(entry.spec.timeouts, ready_s=.03))
            with self.assertRaisesRegex(RuntimeError, "timeout"), Runtime(plan, factory):
                self.fail()
        with Runtime(*local_plan()):
            pass


class RunTests(LaptopTestCase):
    def setUp(self):
        super().setUp()
        self.objects.tracks = ObjectTracks()
        self.bottle = Box("bottle", .3, .4, .2, .2)
        self.scene([self.bottle])

    def scene(self, boxes):
        self.face.output = replace(self.face.output, timestamp=self.now)
        self.objects.tracks.update(self.now, 1.5, boxes)

    def follow(self):
        return self.rt.start("follow_object", {"object": "bottle"})

    def test_book_interrupts_idle_during_voice(self):
        book = replace(self.bottle, label="book")
        self.now += 60
        self.scene([book])
        self.rt.tick()
        idle = self.rt.by_name("idle_motion")
        self.assertIsNotNone(idle)
        self.now += .75
        self.scene([book])
        self.rt.tick()
        self.rt.tick()
        self.assertEqual(self.rt.get(idle.id)["reason"], "interrupted")
        follow = self.rt.by_name("follow_object")
        self.assertEqual(follow.phase, "RUNNING")
        self.assertEqual(follow.arguments, {"object": "book"})

    def test_book_does_not_displace_or_restart_manual_follow(self):
        book = replace(self.bottle, label="book")
        manual = self.follow()["run_id"]
        for _ in range(3):
            self.now += .5
            self.scene([book, self.bottle])
            self.rt.tick()
        self.assertEqual(self.rt.by_name("follow_object").id, manual)
        self.rt.cancel(manual)
        explicit = self.rt.start("follow_object", {"object": "book"})
        self.assertEqual(explicit["trigger"], "explicit")
        self.rt.tick()
        self.rt.cancel(explicit["run_id"])
        for _ in range(3):
            self.now += .5
            self.scene([book])
            self.rt.tick()
        self.assertIsNone(self.rt.by_name("follow_object"))

    def test_follow_logs_request_frame_scores_once(self):
        # A phone scores 25% on the same box that a remote wins at 75%.
        logits = np.full((1, 2, len(COCO_LABELS)), -10.)
        logits[0, 0, COCO_LABELS.index("cell phone")] = -np.log(3)
        logits[0, 0, COCO_LABELS.index("remote")] = np.log(3)
        logits[0, 0, COCO_LABELS.index("bottle")] = 1.
        logits[0, 1, COCO_LABELS.index("bottle")] = 0.
        boxes = np.array([[[.7, .4, .2, .2], [.3, .4, .2, .2]]])
        with patch("onnxruntime.get_available_providers", return_value=[]), patch("onnxruntime.InferenceSession") as session:
            session.return_value.run.return_value = (logits, boxes)
            model = Yolo26("mock.onnx")
            detections = model.detect(np.zeros((24, 36, 3), np.uint8))
        self.objects.tracks.update(self.now, 1.5, detections, model.last_candidates)
        self.now += .125
        with self.assertLogs("behavior_controllers.behaviors.follow_object", level="INFO") as logs:
            miss = self.rt.start("follow_object", {"object": "cell phone"})
            self.assertEqual(miss["reason"], "target_unavailable")
            self.assertEqual(self.follow()["status"], "RUNNING")
            self.rt.tick()
            self.rt.tick()
        missed, matched = [record.getMessage() for record in logs.records]
        self.assertIn("cell phone | matches=0 | confidence 25% | cutoff 35% | below cutoff", missed)
        self.assertIn("higher score on same box: remote 75%", missed)
        self.assertIn("frame age 125 ms", missed)
        self.assertIn("bottle | matches=1 | confidence 50%", matched)
        self.assertNotIn("remote", matched)

    def test_follow_rejects_unsupported_objects_and_selectors(self):
        for args in ({"object": "dog"}, {"object": "bottle", "side": "left"}, {"object": "bottle", "track_id": 1}):
            with self.subTest(args=args):
                run = self.rt.start("follow_object", args)
                self.assertEqual(run["category"], "VALIDATION_FAILURE")

    def test_stale_follow_request_cannot_reuse_active_track(self):
        run = self.follow()
        self.now += .51
        rejected = self.follow()
        self.assertEqual(rejected["reason"], "stale_detections")
        self.assertEqual(rejected["failure_phase"], "VALIDATING")
        self.assertEqual(self.rt.get(run["run_id"])["phase"], "RUNNING")

    def test_follow_requires_one_visible_match_throughout(self):
        other = replace(self.bottle, x=.8)
        self.scene([self.bottle, other])
        rejected = self.follow()
        self.assertEqual(rejected["reason"], "ambiguous_target")
        self.assertEqual(rejected["category"], "PRECONDITION_FAILURE")
        self.now += .1
        self.scene([self.bottle, replace(other, label="book")])
        run = self.follow()
        self.assertEqual(run["status"], "RUNNING")
        self.now += .1
        self.scene([self.bottle, other])
        self.rt.tick()
        failed = self.rt.get(run["run_id"])
        self.assertEqual(failed["reason"], "ambiguous_target")
        self.assertEqual(failed["category"], "INVARIANT_FAILURE")
        self.assertEqual(failed["failure_phase"], "RUNNING")
        self.assertFalse(self.rt.resources.snapshot()["lamp.motion"])

    def test_follow_rechecks_on_entry_before_steering(self):
        self.now += 60
        self.scene([self.bottle])
        self.rt.tick()
        self.assertEqual(self.rt.by_name("idle_motion").phase, "RUNNING")
        request = self.follow()
        self.assertEqual(request["phase"], "ACQUIRING")
        self.now += .1
        self.scene([self.bottle, replace(self.bottle, x=.8)])
        with patch.object(self.rt.sessions["robot"], "start") as start:
            self.rt.tick()
            start.assert_not_called()
        failed = self.rt.get(request["run_id"])
        self.assertEqual(failed["reason"], "ambiguous_target")
        self.assertEqual(failed["category"], "INVARIANT_FAILURE")
        self.assertFalse(self.rt.resources.snapshot()["lamp.motion"])

    def test_follow_checks_and_steers_from_one_scene_per_tick(self):
        run = self.follow()["run_id"]
        follower = self.rt.active[run].handler
        with patch.object(follower.ctx, "output", wraps=follower.ctx.output) as output:
            self.now += .1
            self.scene([replace(self.bottle, x=.8)])  # Different bottle, original briefly hidden.
            self.rt.tick()
            output.assert_called_once_with("detect_objects")
            self.assertIsNone(follower.operation)
            self.now += .1
            self.scene([self.bottle])
            self.rt.tick()
            self.assertEqual(output.call_count, 2)
            self.assertIsNotNone(follower.operation)
        self.now += .1
        self.objects.tracks.update(self.now, 2., [self.bottle])  # Aspect change retires the original ID.
        self.rt.tick()
        self.assertEqual(self.rt.get(run)["reason"], "target_lost")
        self.assertEqual(self.rt.get(run)["category"], "INVARIANT_FAILURE")

    def test_acknowledge_repeats_sdk_nod_for_each_cycle(self):
        for invalid in (0, 1.5, 1001):
            self.assertEqual(self.rt.start("acknowledge", {"cycles": invalid})["status"], "FAILED")
        for count in (1, 2, 5):
            with self.subTest(cycles=count), patch.object(self.rt.sessions["robot"], "start") as start:
                start.return_value.poll.return_value = {"status": "completed"}
                run = self.rt.start("acknowledge", {"cycles": count})["run_id"]
                for _ in range(count):
                    self.rt.tick()
                self.assertEqual(self.rt.get(run)["result"], {"cycles": count})
                self.assertEqual(start.call_count, count)
                start.assert_called_with("nod", {})

    def test_capture_and_loan(self):
        run = self.follow()["run_id"]
        self.assertEqual(self.follow()["run_id"], run)
        self.assertEqual(self.rt.start("capture_frame")["result"]["mime_type"], "image/png")
        self.assertEqual(len(self.rt.resources.snapshot()["camera.rgb"]), 3)
        self.assertNotIn("camera.session", self.rt.resources.snapshot())
        bad = self.rt.start("follow_object", {"object": "book"})
        self.assertEqual(bad["reason"], "target_unavailable")
        nod = self.rt.start("acknowledge")["run_id"]
        self.assertEqual(self.rt.resources.snapshot()["lamp.motion"], {nod: "write"})
        self.assertEqual(self.rt.start("acknowledge")["reason"], "already_running")
        for _ in range(100):
            self.now += .1
            self.scene([self.bottle])
            self.rt.tick()
        self.assertTrue(self.rt.ready)
        self.assertEqual(self.rt.get(nod)["result"]["cycles"], 3)
        self.assertEqual(self.rt.resources.snapshot()["lamp.motion"], {run: "write"})
        self.assertIn("returned", self.rt.get(run)["events"])
        self.assertEqual(self.rt.cancel(run), self.rt.cancel(run))

    def test_hold_resume_and_loss(self):
        started = self.follow()
        run = started["run_id"]
        follower = self.rt.active[run].handler
        self.now += .5
        self.rt.tick()
        self.assertIsNotNone(follower.operation)
        self.now += .01
        self.rt.tick()
        self.assertIsNone(follower.operation)
        self.scene([self.bottle])
        self.rt.tick()
        self.assertIsNotNone(follower.operation)
        self.assertEqual(self.rt.get(run)["events"], started["events"])
        nod = self.rt.start("acknowledge")["run_id"]
        self.now += 1
        self.rt.tick()
        self.assertEqual(self.rt.get(run)["status"], "RUNNING")
        self.now += .01
        self.rt.tick()
        failed = self.rt.get(run)
        self.assertEqual(failed["reason"], "target_lost")
        self.assertEqual(failed["category"], "INVARIANT_FAILURE")
        self.assertEqual(failed["failure_phase"], "SUSPENDED")
        self.assertEqual(self.rt.resources.snapshot()["lamp.motion"], {nod: "write"})
        self.rt.cancel(nod)
        self.assertFalse(self.rt.resources.snapshot()["lamp.motion"])

    def test_stale_frame_release(self):
        source = self.rt.plan.providers["robot"].robot.camera
        for age in (.21, -.01):
            source.clock = lambda age=age: self.now - age
            self.assertEqual(self.rt.start("capture_frame")["reason"], "stale_frame")
            self.assertEqual(len(self.rt.resources.snapshot()["camera.rgb"]), 2)

    def test_failed_borrower_start_restores_motion(self):
        run = self.follow()["run_id"]
        with patch.object(self.rt.sessions["robot"], "start", side_effect=RuntimeError("driver")):
            self.assertEqual(self.rt.start("acknowledge")["reason"], "execution_failed")
        self.assertEqual(self.rt.resources.snapshot()["lamp.motion"], {run: "write"})

    def test_failed_borrower_stop_cannot_restart_tracking(self):
        follow = self.follow()["run_id"]
        nod = self.rt.start("acknowledge")["run_id"]
        handle = self.rt.active[nod].handler.operation
        session = self.rt.sessions["robot"]
        with patch.object(handle, "cancel", side_effect=RuntimeError("stop failed")), \
                patch.object(session, "start", wraps=session.start) as start:
            failed = self.rt.cancel(nod)
            self.rt.tick()
            start.assert_not_called()
        self.assertEqual(failed["category"], "CLEANUP_FAILURE")
        self.assertEqual(self.rt.health, "ASSISTANCE_REQUIRED")
        self.assertFalse(self.rt.resources.loans)
        self.assertFalse(self.rt.resources.snapshot()["lamp.motion"])
        self.assertNotIn("returned", self.rt.get(follow)["events"])
        self.assertEqual(self.rt.get(follow)["reason"], "controller_fault")

    def test_pointing_checks_pose_after_successful_cleanup(self):
        key = self.rt.start("point_at_object", {"object": "bottle", "duration_s": 0.1})["run_id"]
        session = self.rt.sessions["robot"]
        with patch.object(session, "latest", return_value=(self.now, {"is_neutral": False})):
            for _ in range(40):
                self.now += 0.1
                self.scene([self.bottle])
                self.rt.tick()
                if key not in self.rt.active:
                    break
        run = self.rt.get(key)
        self.assertEqual(self.rt.get(run["child_run_ids"][0])["status"], "SUCCESS")
        self.assertEqual((run["category"], run["reason"]), ("POSTCONDITION_FAILURE", "not_neutral"))
        self.assertEqual(self.rt.health, "ASSISTANCE_REQUIRED")

    def test_unconfirmed_point_stop_blocks_neutral_cleanup(self):
        run = self.rt.start("point_at_object", {"object": "bottle"})["run_id"]
        handle = self.rt.active[run].handler.operation
        session = self.rt.sessions["robot"]
        with patch.object(handle, "cancel", side_effect=RuntimeError("stop failed")), \
                patch.object(session, "start", wraps=session.start) as start:
            failed = self.rt.cancel(run)
            self.rt.tick()
            start.assert_not_called()
        self.assertEqual(failed["status"], "FAILED")
        self.assertEqual(failed["cause"]["detail"], "stop failed")
        neutral = self.rt.get(failed["child_run_ids"][0])
        self.assertEqual(neutral["reason"], "unsafe_output")
        self.assertIn("lamp.motion", neutral["detail"])
        self.assertEqual(self.rt.health, "ASSISTANCE_REQUIRED")
        self.assertFalse(self.rt.resources.snapshot()["lamp.motion"])

    def test_unreachable_follow_fails_with_sdk_reason_and_releases_motion(self):
        lamp = self.rt.plan.providers["robot"].robot.body
        lamp.calibration = Calibration(position=(-.12, 0, .725), distance_m=.03)
        result = self.follow()
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["reason"], "execution_failed")
        self.assertIn("aim_light_at", result["detail"])
        self.assertIn("Unreachable", result["detail"])
        self.assertFalse(self.rt.resources.snapshot()["lamp.motion"])
        self.assertIsNone(lamp.state()["motion"])

    def test_detectors_allow_empty_scenes_then_fault_on_stall(self):
        workers = [self.rt.by_name(name) for name in ("detect_objects", "detect_face")]
        self.scene([])
        self.now += 2
        self.rt.tick()
        self.assertTrue(self.rt.ready)
        self.now += .01
        self.rt.tick()
        for worker in workers:
            failed = self.rt.get(worker.id)
            self.assertEqual(failed["reason"], "detector_stalled")
            self.assertEqual(failed["category"], "INVARIANT_FAILURE")
        self.assertEqual(self.rt.health, "FAULTED")
        self.assertFalse(self.rt.ready)

    def test_detector_failure(self):
        run = self.follow()["run_id"]
        worker = self.rt.by_name("detect_objects")
        self.objects.error = RuntimeError("camera disconnected")
        self.objects.tracks.update(self.now - 3, 1.5, [])
        self.rt.tick()
        self.assertFalse(self.rt.ready)
        failed = self.rt.get(worker.id)
        self.assertEqual(failed["reason"], "detector_failed")
        self.assertEqual(failed["category"], "EXECUTION_FAILURE")
        self.assertIn("camera disconnected", failed["detail"])
        self.assertEqual(self.rt.get(run)["reason"], "dependency_failed")


class HttpTests(OfflineTestCase):
    def test_studio_camera_requires_a_readable_rgb_stream(self):
        sdk = RobotAdapter("desk", robot=Robot())
        with Runtime(*plan_for("desk", ["acknowledge"], [sdk])) as rt:
            self.assertIsNone(studio_camera(rt))

    def test_studio_camera_works_without_detectors_and_clears_on_sleep(self):
        sdk = robot_adapter("desk", body=None)
        plan, factory = plan_for("desk", ["capture_frame"], [sdk])
        with Runtime(plan, factory) as rt, Server(rt, 0) as server:
            thread = Thread(target=server.serve_forever, args=(.02,))
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/api/v1/camera.jpg"
                request = Request(url, headers={"X-Catalog-Id": server.catalog_id})
                with self.assertRaises(HTTPError) as error:
                    urlopen(url, timeout=3)
                self.assertEqual(error.exception.code, 403)
                with urlopen(request, timeout=3) as response:
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertEqual(response.headers["Content-Type"], "image/jpeg")
                    self.assertTrue(response.read().startswith(b"\xff\xd8"))
                sdk.robot.camera.latest_frame.reset_mock()
                with patch.object(rt.rest, "mode", "asleep"), self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=3)
                self.assertEqual(error.exception.code, 503)
                sdk.robot.camera.latest_frame.assert_not_called()
            finally:
                server.shutdown()
                thread.join()

    def test_browser_routes(self):
        plan, factory = local_plan()
        with Runtime(plan, factory) as rt, Server(rt, 0) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
            thread.start()
            try:
                base = "http://127.0.0.1:" + str(server.server_port)
                for path in ["/sim/scene.js", "/api/v1/model", "/vendor/three/build/three.module.js"]:
                    with self.assertRaises(HTTPError) as error:
                        urlopen(base+path, timeout=3)
                    self.assertEqual(error.exception.code, 404)
                for path in ["/", "/studio.css", "/studio.js", "/arguments.js", "/views.js"]:
                    with urlopen(base+path, timeout=3) as response:
                        self.assertTrue(response.read())
                with urlopen(base+"/api/v1/actions", timeout=3) as response:
                    catalog = json.load(response)
                    self.assertEqual(catalog["schema_version"], 2)
                    self.assertEqual(catalog["visualizations"], [])
                    self.assertTrue(catalog["camera_preview"])
                    self.assertNotIn("viewer_url", catalog)
                    specs = catalog["behaviors"]
                    self.assertEqual(specs, json.loads(json.dumps(plan.describe()["behaviors"])))
                    self.assertEqual(specs["dance_gangnam"]["presentation"], {"group": "Dances", "icon": "music"})
                    self.assertTrue(specs["acknowledge"]["interface"]["accepts_empty"])
                    self.assertFalse(specs["follow_object"]["interface"]["accepts_empty"])
                    fields = specs["follow_object"]["interface"]["arguments"]["properties"]
                    self.assertEqual(list(fields), ["object"])
                    self.assertEqual(fields["object"]["enum"], sorted(TRACKABLE))
                    self.assertEqual(fields["object"]["examples"], ["bottle"])
                def post(action, body):
                    request = Request(base + "/api/v1/actions/" + action, json.dumps(body).encode(),
                                      {"Content-Type": "application/json"})
                    with urlopen(request, timeout=3) as response:
                        return json.load(response)

                stale = Request(base + "/api/v1/actions/run_behavior", b'{"name":"capture_frame"}',
                                {"Content-Type": "application/json", "X-Catalog-Id": "old"})
                with self.assertRaises(HTTPError) as mismatch:
                    urlopen(stale, timeout=3)
                self.assertEqual(mismatch.exception.code, 409)
                self.assertFalse(rt.history)
                capture = post("run_behavior", {"name": "capture_frame"})
                self.assertEqual(capture["status"], "SUCCESS")
                lamp = rt.sessions["robot"]
                with patch.object(lamp, "latest", wraps=lamp.latest) as read:
                    with urlopen(base+"/api/v1/state?pose=0", timeout=3) as response:
                        state = json.load(response)
                        self.assertEqual(state["catalog_id"], catalog["catalog_id"])
                        self.assertIsNone(state["state"])
                        trace = state["history"][0]
                        self.assertEqual(trace["events"][-1], "completed")
                        self.assertEqual(len(trace["events"]), len(trace["event_ms"]))
                        self.assertEqual(trace["trigger"], "explicit")
                        self.assertEqual(trace["result_mime_type"], "image/png")
                        self.assertNotIn("result", trace)
                    self.assertNotIn(("lamp.state",), [c.args for c in read.call_args_list])
                    with urlopen(base+"/api/v1/state", timeout=3) as response:
                        self.assertIn("joints_deg", json.load(response)["state"])
                    self.assertEqual([c.args for c in read.call_args_list].count(("lamp.state",)), 1)
                with patch.dict(plan.manifests["robot"]["streams"]["lamp.state"],
                                {"required_for_actions": True}), \
                        patch.object(lamp, "latest", side_effect=RuntimeError("state link lost")):
                    with urlopen(base+"/api/v1/state?pose=0", timeout=3) as response:
                        state = json.load(response)
                    self.assertFalse(state["ready"])
                    self.assertEqual(state["health"], "UNAVAILABLE")
                    self.assertEqual(state["fault"], "state link lost")
                with urlopen(base+"/api/v1/state", timeout=3) as response:
                    self.assertTrue(json.load(response)["ready"])
                req = Request(base+"/api/v1/actions/run_behavior",
                              b'{"name":"follow_object","arguments":{"object":"book"}}',
                              {"Content-Type": "application/json"})
                with urlopen(req, timeout=3) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.load(response)["reason"], "target_unavailable")
            finally:
                server.shutdown()
                thread.join()
