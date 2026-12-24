"""Exercise wrist-camera feedback using simulated motors and timestamped detections."""

from importlib.util import find_spec
from math import log, radians, tan
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from helpers import PROFILES, laptop_devices

from behavior_controllers.behaviors.detect_objects.tracks import Box, Candidate, ObjectTracks
from behavior_controllers.deployment import build, plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime

WRIST = PROFILES / "so101/robot-with-camera.yaml"


class WristProfileTests(TestCase):
    def test_offline_inventory_and_event_contract(self):
        plan, _ = build(WRIST, robot_port=None, model=Path(__file__))
        self.assertEqual(set(plan.providers), {"arm", "wrist"})
        self.assertEqual(plan.describe()["launch"], ["detect_face", "detect_objects"])
        self.assertIn("eye_in_hand", plan.manifests["arm"]["operations"]["look_at"])
        self.assertEqual(plan.manifests["arm"]["operations"]["look_at"]["poll_hz"], 56)
        self.assertEqual(plan.entries["follow_object"].resources.required, {"arm.motion": "write"})
        for name, event in (("greet_person", "face_alert"), ("follow_object", "object_alert")):
            self.assertIn(event, [t.event for t in plan.entries[name].spec.activation.triggers])

    def test_small_disjoint_box_uses_motion_tolerance_only_on_wrist(self):
        for moving in (False, True):
            tracks = ObjectTracks(moving_camera=moving)
            for stamp, x in ((1, .3), (1.2, .38)):
                tracks.update(stamp, 1, [Box("book", x, .5, .04, .1)])
            self.assertEqual(tracks.scene.tracks[-1].id == 1, moving)
            tracks.update(1.3, 1, [Box("book", .8, .5, .04, .1)])
            self.assertNotEqual(tracks.scene.tracks[-1].id, 1)


@skipUnless(find_spec("so101_sdk"), "Requires the SO-101 SDK")
class WristTests(TestCase):
    def setUp(self):
        from so101_sdk import Arm
        from so101_sdk.adapter import ArmProvider, WristProvider
        from so101_sdk.motions import WristAim

        self.now = 10.
        def clock():
            return self.now

        self.arm = Arm(clock)
        self.camera = laptop_devices(clock)["camera"]
        providers = [ArmProvider(self.arm, wrist=WristAim()), WristProvider(self.camera)]
        plan, _ = plan_from_profile(profile(WRIST), providers, model=Path(__file__))
        self.model = Mock()
        self.model.classify.return_value = ((), False)
        self.model.detect.return_value = []
        factory = Mock(return_value=self.model)
        self.rt = Runtime(plan, factory, clock=clock)
        with patch("behavior_controllers.behaviors.detect_face.handler.DetectFace.model", return_value=self.model):
            self.rt.__enter__()
        self.addCleanup(self.rt.close)
        self.face = self.rt.by_name("detect_face").handler
        self.objects = self.rt.by_name("detect_objects").handler
        self.face.close()
        self.objects.close()
        factory.assert_called_once_with(wrist=True)

    def sample(self, dt, *positions, face=None, face_y=.5, label="book", lag=0):
        self.now += dt
        stamp = self.now - lag
        self.model.classify.return_value = ((), False) if face is None else (((face, face_y, 1.5),), True)
        self.face.process(self.model, stamp, None)
        self.objects.tracks.update(stamp, 1.5, [Box(label, x, .5, .2, .2) for x in positions])
        self.rt.tick()
        self.assertIsNone(self.rt.fault)

    def test_reconnect_stops_aiming_but_keeps_workers_and_manual_actions_alive(self):
        self.sample(.2, .7)
        run = self.rt.start("follow_object", {"object": "book"})
        self.sample(.2, .7)
        self.assertEqual(self.arm.active.name, "look_at")
        original = self.camera.latest_frame.side_effect
        self.camera.latest_frame.side_effect = BlockingIOError("camera reconnecting")
        for _ in range(8):
            self.now += .1
            for worker in (self.objects, self.face):
                worker._sample_frame(self.model)
                self.assertFalse(worker.ready())
            self.rt.tick()
            self.assertIsNone(self.arm.active)
            self.assertTrue(self.rt.ready)
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "dependency_failed")
        self.rt.start("neutral")
        for _ in range(6):
            self.now += 1
            for worker in (self.objects, self.face):
                worker._sample_frame(self.model)
            self.rt.tick()
            self.assertIsNone(self.rt.fault)
        self.assertTrue(self.arm.latest_state()[1]["is_neutral"])
        self.camera.latest_frame.side_effect = original
        self.now += .2
        for worker in (self.objects, self.face):
            worker._sample_frame(self.model)
            self.assertTrue(worker.ready())
        self.rt.tick()
        self.assertIsNone(self.arm.active)
        self.sample(.2, .7, label="bottle")
        self.rt.start("follow_object", {"object": "bottle"})
        self.sample(.2, .7, label="bottle")
        self.assertEqual(self.arm.active.name, "look_at")

    def test_reconnect_requires_new_dwell_and_does_not_hide_dead_workers(self):
        self.sample(.2, face=.5)
        self.now += .3
        original = self.camera.latest_frame.side_effect
        self.camera.latest_frame.side_effect = BlockingIOError("temporary")
        self.face._sample_frame(self.model)
        self.camera.latest_frame.side_effect = original
        self.sample(.3, face=.5)
        self.assertIsNone(self.rt.by_name("greet_person"))
        self.sample(.6, face=.5)
        self.assertIsNotNone(self.rt.by_name("greet_person"))
        self.camera.latest_frame.side_effect = BlockingIOError("temporary")
        self.face._sample_frame(self.model)
        self.now += 2.1
        self.assertFalse(self.face.not_stalled())

    def test_automatic_follow_corrects_once_per_settled_frame_and_holds_center(self):
        self.sample(.2, .68)
        self.sample(.8, .68)
        follow = self.rt.by_name("follow_object")
        self.assertEqual(follow.trigger, "event")
        self.assertIsNone(self.arm.active)
        self.sample(.2, .68)
        self.assertEqual(self.arm.active.name, "look_at")
        self.sample(.29, .66)
        self.assertIsNone(self.arm.active)
        self.sample(.18, .62, lag=.1)
        self.assertIsNone(self.arm.active)
        self.rt.tick()
        self.assertIsNone(self.arm.active)
        self.sample(.1, .61)
        self.assertGreater(self.arm.active.path[-1][1].shoulder_pan, 4)
        self.sample(.29, .56)
        self.sample(.2, .51)
        self.assertIsNone(self.arm.active)
        self.assertGreater(self.arm.latest_state()[1]["joints_deg"]["shoulder_pan"], 4)
        self.assertEqual(follow.receipt()["events"].count("object_follow_started"), 1)
        self.rt.cancel(follow.id)
        self.sample(.3, .51)
        self.sample(.9, .51)
        self.assertIsNone(self.rt.by_name("follow_object"))

    def test_stationary_target_converges_from_both_sides(self):
        # Project a fixed bearing into a camera with a different FOV from the assumed 70°.
        for bearing in (18, -18):
            def image_x():
                pan = self.arm.latest_state()[1]["joints_deg"]["shoulder_pan"]
                return .5 + tan(radians(bearing - pan)) / (2 * tan(radians(32)))

            self.assertTrue(self.arm.latest_state()[1]["is_neutral"])
            self.sample(.2, image_x(), label="bottle")
            run = self.rt.start("follow_object", {"object": "bottle"})
            for _ in range(80):
                self.sample(.1, image_x(), label="bottle")
            receipt = self.rt.get(run["run_id"])
            self.assertEqual(receipt["status"], "RUNNING", receipt)
            self.assertIsNone(self.arm.active)
            self.assertLessEqual(abs(image_x() - .5), .04)
            self.rt.cancel(run["run_id"])
            self.rt.start("neutral")
            self.sample(1.)

    def test_moving_target_reuses_one_motion_and_survives_a_steady_lag(self):
        self.sample(.2, .58, label="bottle")
        run = self.rt.start("follow_object", {"object": "bottle"})
        self.sample(.2, .58, label="bottle")
        motion = self.arm.active
        pans = []
        for _ in range(10):
            self.sample(.14, .58, label="bottle")
            self.assertIs(self.arm.active, motion)
            pans.append(self.arm.backend.read().shoulder_pan)
        self.assertTrue(all(b > a for a, b in zip(pans, pans[1:])))
        self.assertGreater(pans[-1], 8)
        self.assertEqual(self.rt.get(run["run_id"])["status"], "RUNNING")
        self.sample(.04)
        self.assertIsNone(self.arm.active)
        held = self.arm.backend.read()
        self.sample(.3)
        self.assertEqual(self.arm.backend.read(), held)

    def test_moving_face_needs_a_settled_confirmation_and_stops_on_loss(self):
        self.sample(.2, face=.74)
        self.rt.start("greet_person")
        self.sample(.2, face=.74)
        first = self.arm.active
        self.sample(.1, face=.68)
        self.assertIs(self.arm.active, first)
        self.assertGreater(first.path[0][1].shoulder_pan, 4)
        self.sample(.09, face=.58)
        self.assertIs(self.arm.active, first)
        self.sample(.08)
        self.assertIsNone(self.arm.active)
        self.sample(.2, face=.54)
        self.assertEqual(self.arm.active.name, "greet_image")

    def test_stale_or_repeated_frame_cannot_extend_a_move(self):
        self.sample(.2, .75)
        self.rt.start("follow_object", {"object": "book"})
        self.sample(.2, .75)
        motion = self.arm.active
        self.now += .14
        self.rt.tick()
        self.now += .15
        self.rt.tick()
        self.assertIsNone(self.arm.active)
        self.assertEqual(self.arm.backend.read().shoulder_pan, 4)
        self.assertEqual(motion.status, "completed")

    def test_motion_cannot_rearm_a_greeting_or_start_an_object_follow(self):
        self.sample(.2, face=.65)
        self.sample(.6, face=.65)
        greeting = self.rt.by_name("greet_person")
        self.assertEqual(greeting.trigger, "event")
        self.sample(.2, face=.65)
        self.assertEqual(self.arm.active.name, "look_at")
        self.sample(.29, face=.57)
        self.sample(.2, face=.51)
        self.assertEqual(self.arm.active.name, "greet_image")
        self.sample(1, .5)
        self.sample(.7, .5)
        self.assertEqual(self.rt.get(greeting.id)["status"], "SUCCESS")
        self.assertTrue(self.arm.latest_state()[1]["is_neutral"])
        self.rt.start("spin")
        for _ in range(8):
            self.sample(1, .5)
        self.assertIsNone(self.arm.active)
        self.sample(.2, face=.5)
        self.sample(.6, face=.5)
        self.assertIsNone(self.rt.by_name("greet_person"))
        self.assertNotIn("object_alert", self.rt.by_name("detect_objects").receipt()["events"])
        for _ in range(5):
            self.sample(.8)
        self.sample(.25, face=.5)
        self.sample(.6, face=.5)
        self.assertIsNotNone(self.rt.by_name("greet_person"))

    def test_point_holds_only_after_alignment_then_returns_neutral(self):
        def sample(dt, x):
            self.sample(dt, x, label="bottle")
        sample(.2, .36)
        run = self.rt.start("point_at_object", {"object": "bottle", "duration_s": 1})
        sample(.2, .36)
        sample(.29, .42)
        sample(.2, .48)
        sample(.9, .55)
        self.assertIsNone(self.arm.active)
        self.assertLess(self.arm.latest_state()[1]["joints_deg"]["shoulder_pan"], 0)
        sample(.11, .55)
        self.assertEqual(self.arm.active.name, "neutral")
        sample(.9, .55)
        self.assertTrue(self.arm.latest_state()[1]["is_neutral"])
        self.assertEqual(self.rt.get(run["run_id"])["status"], "SUCCESS")

    def test_point_pauses_mid_move_and_resumes_only_on_the_original_track(self):
        self.sample(.2, .65)
        run = self.rt.start("point_at_object", {"object": "book", "duration_s": .1})
        self.sample(.2, .65)
        self.assertEqual(self.arm.active.name, "look_at")
        self.sample(.1)
        self.assertIsNone(self.arm.active)
        held = self.arm.backend.read()
        self.sample(.3)
        self.sample(.4)
        self.assertEqual(self.arm.backend.read(), held)
        self.assertIsNone(self.arm.active)
        self.sample(.15, .58)
        self.assertEqual(self.arm.active.name, "look_at")
        self.sample(.29, .53)
        self.sample(.2, .51)
        self.sample(.11)
        self.assertEqual(self.arm.active.name, "neutral")
        self.sample(.9)
        receipt = self.rt.get(run["run_id"])
        self.assertEqual(receipt["status"], "SUCCESS")
        self.assertEqual(receipt["events"].count("object_not_detected"), 1)
        self.assertEqual(receipt["events"].count("object_reacquired"), 1)

    def test_point_clicked_during_dropout_waits_without_using_old_coordinates(self):
        self.sample(.2, .65)
        self.sample(.1)
        run = self.rt.start("point_at_object", {"object": "book"})
        self.assertEqual(run["status"], "RUNNING")
        self.sample(.5)
        self.assertIsNone(self.arm.active)
        self.sample(.25, .6)
        self.assertEqual(self.arm.active.name, "look_at")
        self.assertIn("object_reacquired", self.rt.get(run["run_id"])["events"])
        self.rt.cancel(run["run_id"])
        self.sample(.9)
        self.assertEqual(self.rt.get(run["run_id"])["status"], "CANCELLED")

    def test_point_missing_frames_do_not_extend_deadline_and_cleanup_returns_neutral(self):
        self.sample(.2, .65)
        run = self.rt.start("point_at_object", {"object": "book"})
        self.sample(.2, .65)
        self.sample(.12)
        self.sample(.86)
        self.assertIsNone(self.arm.active)
        self.assertEqual(self.rt.get(run["run_id"])["status"], "RUNNING")
        self.sample(.03)
        self.assertEqual(self.arm.active.name, "neutral")
        self.sample(.9)
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "target_unavailable")
        self.assertTrue(self.arm.latest_state()[1]["is_neutral"])

    def test_point_wait_rejects_ambiguity_and_expired_track_without_motion(self):
        self.sample(.2, .65)
        self.sample(.1)
        run = self.rt.start("point_at_object", {"object": "book"})
        self.sample(.2, .65, .3)
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "ambiguous_target")
        self.sample(1.01)
        miss = self.rt.start("point_at_object", {"object": "book"})
        self.assertEqual(miss["reason"], "target_unavailable")
        self.assertIsNone(self.arm.active)

    def test_point_stale_scene_cannot_restart_motion_or_renew_wait(self):
        self.sample(.2, .65)
        self.sample(.1)
        run = self.rt.start("point_at_object", {"object": "book"})
        self.sample(.7, .65, lag=.55)
        self.assertIsNone(self.arm.active)
        self.now += .21
        self.rt.tick()
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "stale_detections")
        self.assertIsNone(self.arm.active)

    def test_point_miss_names_requested_and_currently_visible_labels(self):
        self.sample(.2, .5, label="bottle")
        miss = self.rt.start("point_at_object", {"object": "book"})
        self.assertEqual(miss["reason"], "target_unavailable")
        self.assertIn("No match for book", miss["detail"])
        self.assertIn("Detected bottle", miss["detail"])
        self.sample(.1)
        miss = self.rt.start("point_at_object", {"object": "book"})
        self.assertIn("No supported objects detected", miss["detail"])
        self.assertIsNone(self.arm.active)

    def test_missed_object_reports_confidence_for_point_and_follow(self):
        self.sample(.2)
        candidates = (Candidate("bottle", -1., "bottle", -1., log(.30 / .70)),)
        self.objects.tracks.update(self.now, 1.5, [], candidates)
        for name in ("point_at_object", "follow_object"):
            miss = self.rt.start(name, {"object": "bottle"})
            self.assertEqual(miss["reason"], "target_unavailable")
            self.assertIn("bottle confidence 26.9% | cutoff 30%", miss["detail"])
            self.assertIsNone(self.arm.active)

    def test_greeting_accepts_near_center_without_chasing_small_errors(self):
        # Replay the observed approach up to the first acceptable face position.
        positions = [(.33, .08), (.36, .13), (.42, .17), (.47, .21), (.48, .27),
                     (.49, .32), (.49, .36), (.49, .40), (.49, .42)]
        self.sample(.2, face=.33)
        run = self.rt.start("greet_person")
        for x, y in positions[:-1]:
            self.sample(.2, face=x, face_y=y)
            self.assertEqual(self.arm.active.name, "look_at")
            if x == .49:
                self.assertEqual(self.arm.active.path[-1][1].shoulder_pan, self.arm.active.start.shoulder_pan)
            self.sample(.29, face=x)
            self.assertIsNone(self.arm.active)
        self.sample(.2, face=positions[-1][0], face_y=positions[-1][1])
        self.assertEqual(self.arm.active.name, "greet_image")
        self.sample(1.7)
        self.assertEqual(self.rt.get(run["run_id"])["status"], "SUCCESS")
        self.assertTrue(self.arm.latest_state()[1]["is_neutral"])

    def test_greeting_waits_for_fresh_frame_and_pointing_stays_precise(self):
        self.sample(.2, face=.7)
        self.rt.start("greet_person")
        self.sample(.2, face=.7)
        self.sample(.29, face=.68)
        self.sample(.05, face=.56)
        self.assertIsNone(self.arm.active)
        self.sample(.04, face=.56)
        self.assertEqual(self.arm.active.name, "greet_image")
        self.sample(1.7)
        self.sample(.2, .56)
        run = self.rt.start("point_at_object", {"object": "book"})
        self.sample(.2, .56)
        self.assertEqual(self.arm.active.name, "look_at")
        self.rt.cancel(run["run_id"])
        self.sample(.9)

    def test_follow_stops_on_ambiguity_loss_or_no_improvement(self):
        self.sample(.2, .7)
        run = self.rt.start("follow_object", {"object": "book"})
        self.sample(.2, .7)
        self.sample(.1, .7, .3)
        self.assertIsNone(self.arm.active)
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "ambiguous_target")
        self.sample(.2, .7)
        run = self.rt.start("follow_object", {"object": "book"})
        self.sample(.2, .7)
        self.sample(.1)
        self.assertIsNone(self.arm.active)
        self.sample(1)
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "target_lost")
        self.sample(.2, .7)
        run = self.rt.start("follow_object", {"object": "book"})
        for _ in range(8):
            self.sample(.29, .7)
        self.assertIsNone(self.arm.active)
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "aim_not_converging")

    def test_follow_resumes_only_on_a_new_frame_after_a_loan(self):
        self.sample(.2, .56)
        self.rt.start("follow_object", {"object": "book"})
        self.sample(.2, .56)
        nod = self.rt.start("acknowledge")
        self.assertEqual(self.arm.active.name, "nod")
        self.sample(.7, .57)
        self.assertEqual(self.rt.get(nod["run_id"])["status"], "SUCCESS")
        self.rt.tick()
        self.assertIsNone(self.arm.active)
        self.sample(.2, .57)
        self.assertEqual(self.arm.active.name, "look_at")

    def test_point_refuses_to_switch_targets_and_cleans_up(self):
        self.sample(.2, .65)
        run = self.rt.start("point_at_object", {"object": "book"})
        self.sample(.2, .65)
        self.sample(.29, .6)
        self.sample(.2, .2)
        self.assertEqual(self.arm.active.name, "neutral")
        self.sample(.9)
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "target_unavailable")
        self.assertTrue(self.arm.latest_state()[1]["is_neutral"])

    def test_event_greeting_waits_through_a_missed_frame_after_a_correction(self):
        self.sample(.2, face=.65)
        self.sample(.6, face=.65)
        run = self.rt.by_name("greet_person")
        self.sample(.2, face=.65)
        self.assertEqual(self.arm.active.name, "look_at")
        self.sample(.29)
        self.sample(.2)
        self.sample(.2)
        self.assertIsNone(self.arm.active)
        self.assertEqual(run.receipt()["events"].count("face_not_detected"), 1)
        self.sample(.2, face=.51)
        self.assertEqual(self.arm.active.name, "greet_image")
        self.assertIn("face_reacquired", run.receipt()["events"])
        self.sample(1.7)
        self.assertEqual(self.rt.get(run.id)["status"], "SUCCESS")

    def test_face_present_but_not_qualifying_waits_and_multiple_faces_abort(self):
        self.sample(.2, face=.5)
        run = self.rt.start("greet_person")
        for targets in ((), ((.5, .5, 1.5), (.8, .5, 1.5))):
            self.now += .2
            self.model.classify.return_value = (targets, True)
            self.face.process(self.model, self.now, None)
            self.rt.tick()
            self.assertIsNone(self.arm.active)
        receipt = self.rt.get(run["run_id"])
        self.assertIn("face_below_greeting_threshold", receipt["events"])
        self.assertEqual(receipt["reason"], "ambiguous_face")

    def test_lost_face_does_not_snap_at_the_old_bearing(self):
        self.sample(.2, face=.3)
        run = self.rt.start("greet_person")
        self.sample(.2, face=.3)
        self.sample(.29)
        self.sample(.2)
        self.assertEqual(self.rt.get(run["run_id"])["status"], "RUNNING")
        self.assertIsNone(self.arm.active)
        self.sample(.6)
        self.sample(.41)
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "face_unavailable")
        self.assertIsNone(self.arm.active)
