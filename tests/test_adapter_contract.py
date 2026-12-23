"""Reusable provider checks and controller-side tests for optional adapter features."""

import unittest
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from importlib.util import find_spec
from math import isfinite
from time import monotonic
from typing import ClassVar
from unittest.mock import Mock, patch

from behavior_adapter.manifest import inventory

from behavior_adapter import schemas
from behavior_controllers.deployment import plan_for
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.schema.dependencies import operation, stream

from helpers import RECEIVER, music_selection


class ProviderContract:
    """Supply a simulated provider, a readable stream and a long-running operation."""

    def test_discovery_and_claims(self):
        provider = self.make_provider()
        before = deepcopy(provider.describe())
        manifests, _, ports = inventory(self.robot_id, [provider])
        self.assertEqual(manifests[before["provider"]], before)
        for check in (self.sensor, self.command):
            key, kind, info = ports[check.name]
            self.assertEqual(key, before["provider"])
            self.assertEqual((kind, info.get("input", ""), info["output"]),
                             (check.kind, check.input, check.output))
            self.assertIn(check.access, info["claims"].values())
        with provider.open() as session:
            timestamp, payload = session.latest(self.sensor.name)
            self.assertTrue(isfinite(timestamp))
            self.assertIsNotNone(payload)
            self.assertEqual(provider.describe(), before)

    def test_cancellation_is_complete_and_idempotent(self):
        with self.make_provider().open() as session:
            handle = session.start(self.command.name, dict(self.arguments))
            running = handle.poll()
            self.assertEqual(running["status"], "running")
            self.assertIn("result", running)
            self.assertIsNone(handle.cancel())
            stopped = handle.poll()
            self.assertEqual(stopped["status"], "cancelled")
            self.assertIn("result", stopped)
            replacement = session.start(self.command.name, dict(self.arguments))
            handle.cancel()
            self.assertEqual(replacement.poll()["status"], "running")
            replacement.cancel()

    def test_session_reopens_after_exit(self):
        provider = self.make_provider()
        with provider.open() as session:
            handle = session.start(self.command.name, dict(self.arguments))
            self.assertEqual(handle.poll()["status"], "running")
        with provider.open() as session:
            next_handle = session.start(self.command.name, dict(self.arguments))
            self.assertEqual(next_handle.poll()["status"], "running")
            next_handle.cancel()


class CartMove:
    active = True

    def poll(self):
        return {"status": "running" if self.active else "cancelled", "result": {}}

    def cancel(self):
        self.active = False


class Cart:
    """An independent in-process adapter with a single drive and odometry."""

    move = None

    def describe(self):
        return {
            "version": 1, "robot_id": "cart", "provider": "drive",
            "resources": ["wheels", "encoder"],
            "streams": {"distance": {"output": "metres.v1", "claims": {"encoder": "read"}}},
            "operations": {"roll": {"input": schemas.EMPTY, "output": "travel.v1",
                                    "claims": {"wheels": "write"}}},
        }

    @contextmanager
    def open(self):
        try:
            yield self
        finally:
            if self.move:
                self.move.cancel()

    def latest(self, name):
        if name != "distance":
            raise ValueError(name)
        return monotonic(), 0.0

    def start(self, name, arguments):
        if name != "roll" or arguments or (self.move and self.move.active):
            raise ValueError("Invalid or busy drive")
        self.move = CartMove()
        return self.move


class CartContractTests(ProviderContract, unittest.TestCase):
    robot_id = "cart"
    make_provider = Cart
    sensor = stream("distance", "metres.v1")
    command = operation("roll", access="write", output="travel.v1")
    arguments: ClassVar[dict] = {}


@unittest.skipUnless(find_spec("robot_lamp_sdk"), "Requires the optional lamp adapter")
class LampContractTests(ProviderContract, unittest.TestCase):
    robot_id = "sim_lamp"
    sensor = stream("lamp.state", "lamp-state.v1")
    command = operation("nod", access="write", output=schemas.PLAYBACK)
    arguments: ClassVar[dict] = {}

    def make_provider(self):
        from robot_lamp_sdk import Robot
        from robot_lamp_sdk.adapter import RobotAdapter

        return RobotAdapter(self.robot_id, robot=Robot(clock=lambda: 0.0))


def device(name, resource, *, operations=None, streams=None, **features):
    provider = Mock()
    provider.describe.return_value = {
        "version": 1, "robot_id": "fixture", "provider": name, "resources": [resource],
        "operations": operations or {}, "streams": streams or {}, **features,
    }
    return provider


class OptionalFeaturesTests(unittest.TestCase):
    def test_music_without_sway_only_acquires_the_speaker(self):
        speaker = device("sink", "speaker", operations={
            "stream_audio": {"input": schemas.EMPTY, "output": schemas.AUDIO_STREAM, "claims": {"speaker": "write"},
                                 "sample_rate": 8000, "drainable": True},
        })
        speaker.open.return_value = nullcontext(speaker)
        speaker.start.return_value.poll.return_value = dict(status="running", available_frames=8000,
                                                            rendered_frames=0, queued_frames=0)
        plan, factory = plan_for("fixture", ["music_session", "search_music", "play_music", "control_music"], [speaker])
        music = plan.entries["play_music"].describe()
        sway = music["dependencies"]["operations"][-1]
        self.assertEqual(sway["name"], "sway")
        self.assertEqual(sway["resolved"], {"available": False, "provider": None, "claims": {}})
        self.assertEqual(music["resources"]["optional"], {})
        with patch(RECEIVER), Runtime(plan, factory) as runtime:
            run = runtime.start("play_music", music_selection(self, runtime))
            runtime.tick()
            self.assertEqual(run["resources"]["held"], {"speaker": "write"})
            self.assertEqual(runtime.get(run["run_id"])["status"], "RUNNING")
            player = runtime.by_name("play_music").handler
            player.worker.read.return_value = ("user_paused", None)
            runtime.tick()
            paused = runtime.get(run["run_id"])
            self.assertEqual(paused["suspension_reason"], "voluntary")
            self.assertEqual(paused["resources"]["held"], {})
            runtime.start("control_music", {"action": "resume"})
            self.assertEqual(runtime.get(run["run_id"])["resources"]["held"], {"speaker": "write"})
            speaker.start.assert_not_called()
        broken = device("motor", "axis", operations={
            "sway": {"input": schemas.EMPTY, "output": "wrong", "claims": {"axis": "write"}}})
        with self.assertRaisesRegex(ValueError, "sway: incompatible"):
            plan_for("fixture", ["music_session", "search_music", "play_music", "control_music"], [speaker, broken])

    def test_music_reserves_output_without_requiring_a_drainable_stream(self):
        stream = {"input": schemas.EMPTY, "output": schemas.AUDIO_STREAM, "claims": {"speaker": "write"},
                  "sample_rate": 48000, "drainable": True}
        sway = {"input": schemas.EMPTY, "output": schemas.PLAYBACK, "claims": {"axis": "write"}}
        providers = [device("sink", "speaker", operations={"stream_audio": stream}),
                     device("motor", "axis", operations={"sway": sway})]
        plan_for("fixture", ["music_session", "search_music", "play_music", "control_music"], providers)
        stream.pop("drainable")
        plan_for("fixture", ["music_session", "search_music", "play_music", "control_music"], providers)
        for desc, field, value in ((stream, "sample_rate", 0), (stream, "sample_rate", None)):
            old = desc.pop(field)
            if value is not None:
                desc[field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, field):
                plan_for("fixture", ["music_session", "search_music", "play_music", "control_music"], providers)
            desc[field] = old
        for provider in providers:
            provider.open.assert_not_called()

    def test_voice_checks_both_rates_and_ordering_without_opening(self):
        mic = {"output": schemas.MONO_F32, "claims": {"mic": "read"}, "ordered": True, "sample_rate": 16000}
        speaker = {"input": schemas.EMPTY, "output": schemas.AUDIO_STREAM, "claims": {"speaker": "write"},
                   "sample_rate": 48000}
        providers = [device("source", "mic", streams={"audio.input": mic}),
                     device("sink", "speaker", operations={"stream_audio": speaker})]
        plan_for("fixture", ["voice_session_live"], providers)
        for desc, key, invalid in ((mic, "ordered", [None, False, 1, "yes"]),
                                   (mic, "sample_rate", [None, 0, -1, False, "16000"]),
                                   (speaker, "sample_rate", [None, 0, -1, 1.5, True])):
            old = desc.pop(key)
            for value in invalid:
                if value is not None:
                    desc[key] = value
                with self.subTest(field=key, value=value), self.assertRaisesRegex(ValueError, key):
                    plan_for("fixture", ["voice_session_live"], providers)
            desc[key] = old
        for provider in providers:
            provider.open.assert_not_called()

    def test_rest_checks_only_providers_used_by_the_plan(self):
        motion = {"input": schemas.EMPTY, "output": schemas.PLAYBACK, "claims": {"axis": "write"}}
        body = device("body", "axis", operations={"droop": motion, "neutral": motion})
        camera = device("camera", "lens", operations={"capture_frame": {
            "input": schemas.EMPTY, "output": schemas.TIMESTAMPED_PNG, "claims": {"lens": "read"},
        }})
        names = ["scheduler", "droop", "neutral", "rest"]
        for flag in (None, False, "true", 1):
            if flag is not None:
                body.describe.return_value["rest_control"] = flag
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "rest_control"):
                plan_for("fixture", names, [body])
        body.describe.return_value["rest_control"] = True
        plan_for("fixture", names, [body, camera])
        with self.assertRaisesRegex(ValueError, "rest_control.*camera"):
            plan_for("fixture", names + ["capture_frame"], [body, camera])
        camera.describe.return_value["rest_control"] = True
        plan_for("fixture", names + ["capture_frame"], [body, camera])
        body.open.assert_not_called()
        camera.open.assert_not_called()

    def test_parameter_forwarding_needs_a_schema(self):
        light = {"input": schemas.LIGHT, "output": schemas.PLAYBACK, "claims": {"led": "write"}}
        provider = device("light", "led", operations={"set_light": light})
        with self.assertRaisesRegex(ValueError, "set_light: missing operation parameters"):
            plan_for("fixture", ["set_light"], [provider])
        light["parameters"] = {"type": "object", "properties": {"brightness": {"type": "number"}}}
        plan, _ = plan_for("fixture", ["set_light"], [provider])
        self.assertEqual(plan.entries["set_light"].spec.interface.arguments, light["parameters"])
        provider.open.assert_not_called()

    def test_capture_can_wait_for_a_fresh_frame_and_times_out_if_stalled(self):
        camera = device("camera", "lens", operations={"capture_frame": {
            "input": schemas.EMPTY, "output": schemas.TIMESTAMPED_PNG, "claims": {"lens": "read"},
        }})
        session = Mock()
        camera.open.return_value = nullcontext(session)
        delayed, stalled = Mock(), Mock()
        session.start.side_effect = [delayed, stalled]
        snapshot = {"mime_type": "image/png", "data_base64": "aA==", "aspect": 1.0}
        delayed.poll.side_effect = [
            {"status": "running"}, {"status": "completed", "result": dict(snapshot, timestamp=11)},
        ]
        stalled.poll.return_value = {"status": "running"}
        now = 10
        with Runtime(*plan_for("fixture", ["capture_frame"], [camera]), clock=lambda: now) as rt:
            first = rt.start("capture_frame")
            self.assertEqual(first["phase"], "RUNNING")
            now = 11
            rt.tick()
            self.assertEqual(rt.get(first["run_id"])["result"], snapshot)
            second = rt.start("capture_frame")
            now += 5
            rt.tick()
            self.assertEqual(rt.get(second["run_id"])["reason"], "execution_timeout")
            stalled.cancel.assert_called_once_with()
            self.assertFalse(rt.resources.snapshot()["lens"])

    def test_capture_consumes_the_result_once(self):
        camera = device("camera", "lens", operations={"capture_frame": {
            "input": schemas.EMPTY, "output": schemas.TIMESTAMPED_PNG, "claims": {"lens": "read"},
        }})
        session = Mock()
        camera.open.return_value = nullcontext(session)
        snapshot = {"mime_type": "image/png", "data_base64": "aA==", "aspect": 1.0}
        handle = session.start.return_value
        handle.poll.side_effect = [{"status": "completed", "result": dict(snapshot, timestamp=10)}]
        with Runtime(*plan_for("fixture", ["capture_frame"], [camera]), clock=lambda: 10) as runtime:
            receipt = runtime.start("capture_frame")
            self.assertEqual(receipt["status"], "SUCCESS")
            self.assertEqual(receipt["result"], snapshot)
        handle.poll.assert_called_once_with()
