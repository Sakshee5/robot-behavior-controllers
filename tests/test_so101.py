"""Exercise the shared behaviors with the optional arm adapter and no live devices."""

from importlib.util import find_spec
from pathlib import Path
from unittest import skipUnless
from unittest.mock import Mock, patch

from behavior_controllers.behaviors.voice_session.live import session_start
from behavior_controllers.deployment import plan_for, plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime
from helpers import OfflineTestCase, PROFILES, detector, laptop_devices


@skipUnless(find_spec("so101_sdk"), "Requires the SO-101 SDK")
class ArmTests(OfflineTestCase):
    def setUp(self):
        super().setUp()
        from so101_sdk import Arm
        from so101_sdk.adapter import ArmProvider

        self.now = 100.0
        self.arm = Arm(lambda: self.now)
        self.provider = ArmProvider(self.arm)

    def test_laptop_discovery_without_devices(self):
        from so101_sdk.adapter import connect

        providers = connect("so101", 8764, config="laptop")
        deployment = profile(PROFILES / "so101/laptop.yaml")
        plan, _ = plan_from_profile(deployment, providers, model=Path(__file__))
        self.assertEqual(set(plan.entries), set(deployment.names))
        self.assertEqual(plan.state_stream, ("arm", "arm.state"))
        self.assertEqual(plan.entries["follow_object"].resources.required, {"arm.motion": "write"})
        self.assertNotIn("set_light", plan.entries)
        allowed = plan.describe()["behaviors"]["voice_session"]["communication"]["delegates"]
        self.assertIn("acknowledge", allowed)
        self.assertNotIn("set_light", allowed)
        self.assertNotIn("capture_frame", allowed)
        self.assertLessEqual(set(allowed), set(plan.entries))
        self.assertNotIn("lamp.motion", str(plan.describe()))
        self.assertEqual(set(plan.providers), {"arm", "laptop"})

    def test_face_encounter_greets_once_and_returns_to_neutral(self):
        from so101_sdk.adapter import LaptopProvider
        from so101_sdk.laptop import Laptop

        deployment = profile(PROFILES / "so101/laptop.yaml")
        laptop = LaptopProvider(Laptop(**laptop_devices(lambda: self.now)))
        plan, _ = plan_from_profile(deployment, [self.provider, laptop], model=Path(__file__))
        model = Mock()
        model.classify.return_value = ((), False)
        with patch("behavior_controllers.behaviors.detect_face.handler.DetectFace.model", return_value=model), \
                Runtime(plan, detector, clock=lambda: self.now) as rt:
            face = rt.by_name("detect_face").handler
            face.close()
            objects = rt.by_name("detect_objects").handler
            objects.close()
            voice = rt.by_name("voice_session").handler
            prompt = session_start(voice.tools, 24000)["session"]["instructions"]
            self.assertIn("SO-101", prompt)
            self.assertNotIn("lamp", prompt)
            model.classify.return_value = (((.75, .4, 1.5),), True)
            for delta in (.1, .6, .6):
                self.now += delta
                face.process(model, self.now, None)
                rt.tick()
            self.assertEqual(rt.by_name("greet_person").trigger, "event")
            state = self.arm.latest_state()[1]
            self.assertEqual(state["motion"], "greet_image")
            self.assertGreater(state["joints_deg"]["shoulder_pan"], 0)
            self.now += 1.4
            objects.tracks.update(self.now, 1.5, [])
            face.process(model, self.now, None)
            rt.tick()
            self.assertIsNone(rt.fault)
            self.assertTrue(self.arm.latest_state()[1]["is_neutral"])
            self.assertIsNone(rt.by_name("greet_person"))
            self.assertEqual(sum(r["name"] == "greet_person" for r in rt.history.values()), 1)

    def test_motion_resets_idle_deadline(self):
        names = ["scheduler", "idle_motion", "curious"]
        plan, factory = plan_for("so101", names, [self.provider])
        with Runtime(plan, factory, clock=lambda: self.now) as rt:
            self.now += 59
            rt.start("curious")
            self.now += 2
            rt.tick()
            self.assertIsNone(rt.by_name("idle_motion"))
            self.now += 1
            rt.tick()
            self.now += 61
            rt.tick()
            self.assertEqual(self.arm.latest_state()[1]["motion"], "idle_shift")
