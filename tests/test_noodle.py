"""Cross-behavior tests with a simulated body, deterministic clock and no live devices."""

import asyncio
import base64
import json
from importlib.util import find_spec
from threading import Event
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from behavior_controllers.behaviors.detect_face.behavior import FaceScene
from behavior_controllers.behaviors.detect_face.model import Encounter
from behavior_controllers.behaviors.voice_session.audio import VoiceAudio
from behavior_controllers.behaviors.voice_session.live import converse, session_start
from behavior_controllers.behaviors.voice_session.tools import LampTools
from behavior_controllers.deployment import plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.scheduling.sleep import SleepWindow

from helpers import LAPTOP, detector, robot_adapter


class ObservationTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("websockets"), "Optional voice transport")
    def test_live_handshake_and_duplex_audio(self):
        audio = VoiceAudio(48000, 48000)
        tools = LampTools(MagicMock(commands=lambda: {}))
        connected = Event()
        sent = []
        pcm = np.ones(480, dtype="<i2").tobytes()

        class Socket:
            async def send(self, data):
                sent.append(json.loads(data))

            async def recv(self):
                return json.dumps({"type": "session.started"})

            async def __aiter__(self):
                audio.receive([np.ones(960, np.float32)])
                yield json.dumps({"type": "session.output_audio.delta",
                                  "delta": base64.b64encode(pcm).decode()})
                while len(sent) < 2:
                    await asyncio.sleep(.005)
                yield json.dumps({"type": "session.closed"})

        async def run():
            await asyncio.wait_for(converse(audio, tools, "mock-key", connected), timeout=1)

        with patch("websockets.asyncio.client.connect") as connect:
            connect.return_value.__aenter__.return_value = Socket()
            asyncio.run(run())
        self.assertTrue(connected.is_set())
        self.assertEqual([item["type"] for item in sent], ["session.start", "session.input_audio.append"])
        self.assertEqual(len(base64.b64decode(sent[1]["audio"])), 960)
        self.assertEqual(audio.take_output().size, 958)

    def test_dwell_gap_profile_absence_and_reentry(self):
        encounter = Encounter()
        for stamp in (0, .4, .4, 2, 2.4):
            self.assertFalse(encounter.observe(stamp, True, True))
        self.assertTrue(encounter.observe(2.5, True, True))
        for stamp in (3, 4, 5, 6):
            self.assertFalse(encounter.observe(stamp, False, True))
        self.assertFalse(encounter.observe(6.1, True, True))
        self.assertFalse(encounter.observe(6.7, True, True))
        for stamp in (7, 8, 9, 10):
            self.assertFalse(encounter.observe(stamp, False, False))
        self.assertFalse(encounter.observe(10.1, True, True))
        self.assertTrue(encounter.observe(10.7, True, True))

    def test_audio_conversion_is_continuous_and_loan_discards_speech(self):
        audio = VoiceAudio(48000, 48000)
        audio.receive([np.ones(960, np.float32), np.zeros(960, np.float32)])
        data = np.frombuffer(audio.take_input(), "<i2")
        self.assertEqual(data.size, 960)
        self.assertTrue((data[:480] == 32767).all())
        audio.play(data.tobytes())
        audio.set_playback(False)
        audio.play(data.tobytes())
        audio.set_playback(True)
        self.assertIsNone(audio.take_output())
        audio.play(data[:100].tobytes())
        audio.play(data[100:].tobytes())
        self.assertEqual(audio.take_output().size, 1918)


@unittest.skipUnless(find_spec("robot_lamp_sdk"), "Requires the lamp adapter")
class LaptopTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.
        device = MagicMock(sample_rate=48000)
        block = np.zeros(960, np.float32)
        device.latest_block.return_value = (self.now, block)
        device.read_since.side_effect = lambda cursor: (1, ()) if cursor is None else (cursor + 1, (block,))
        provider = robot_adapter("lamp_noodle", microphone=device, clock=lambda: self.now)
        self.robot = provider.robot
        self.robot.camera.clock = lambda: self.now
        self.robot.speaker.stream.return_value.poll.return_value = {"status": "running"}
        deployment = profile(LAPTOP, enable=("voice",))
        plan, _ = plan_from_profile(deployment, [provider], Path(__file__))
        plan.sleep = SleepWindow()  # This fixture controls motion independently of bedtime.
        worker = patch("behavior_controllers.behaviors.voice_session.behavior.LiveWorker")
        self.worker = worker.start().return_value
        self.worker.connected.is_set.return_value = True
        self.addCleanup(worker.stop)
        self.rt = Runtime(plan, detector, clock=lambda: self.now)
        self.rt.__enter__()
        self.addCleanup(self.rt.close)
        self.face = self.rt.by_name("detect_face").handler
        self.objects = self.rt.by_name("detect_objects").handler
        for handler in (self.face, self.objects):
            handler.close()
        self.voice = self.rt.by_name("voice_session")
        self.tools = self.voice.handler.tools
        self.face.output = FaceScene(self.now, ((.5, .5, 1.5),))

    def call(self, key, args, *, status="completed", name="run_behavior"):
        item = {"type": "function_call", "call_id": key, "name": name, "arguments": json.dumps(args)}
        self.tools.observe({"delegation_id": key, "event": {"type": "response.output_item.done", "item": item}})
        self.tools.observe({"delegation_id": key, "event": {"type": "response." + status}})
        self.rt.tick()
        self.rt.tick()
        while not self.tools.replies.empty():
            response = self.tools.replies.get_nowait()
            if response["type"] == "response.item.create":
                return json.loads(response["item"]["output"])

    def test_water_reminder_notifies_voice_while_follow_owns_motion(self):
        self.rt.reminders.clock = lambda: 1800000000 + self.now
        values = {"name": "set_reminder", "arguments": {
            "message": "Water break", "schedule": {"type": "interval", "every_s": 7200},
            "cue": {"type": "point_at_object", "object": "bottle"}}}
        self.assertEqual(self.call("unrequested", values)["status"], "FAILED")
        registered = self.call("requested", dict(values, user_requested=True))
        self.assertEqual(registered["status"], "SUCCESS", registered)
        self.rt.start("follow_object", {"object": "bottle"})
        self.rt.reminders.clock = lambda: 1800000000 + self.now + 7200
        self.rt.tick()
        self.rt.tick()
        self.assertEqual(self.rt.by_name("follow_object").phase, "RUNNING")
        self.assertIsNone(self.rt.by_name("point_at_object"))
        notice, = [r for r in self.tools.replies.queue if "reminder_due" in r.get("content", "")]
        self.assertEqual(json.loads(notice["content"])["message"], "Water break")
        self.assertEqual(self.call("cancel", {"name": "cancel_reminder", "user_requested": True,
                                              "arguments": {"id": registered["result"]["id"]}})["status"], "SUCCESS")

    def test_voice_nap_disconnects_and_reconnects_with_fresh_audio(self):
        from time import monotonic, sleep

        def wait_mode(mode):
            end = monotonic() + 5
            while self.rt.rest.mode != mode:
                self.assertFalse(self.rt.fault, self.rt.fault)
                self.assertLess(monotonic(), end)
                self.now += .02
                self.rt.tick()
                sleep(.002)

        args = {"name": "rest", "arguments": {"duration_s": 15}}
        self.assertEqual(self.call("auto", args)["status"], "FAILED")
        self.call("nap", dict(args, user_requested=True))
        wait_mode("asleep")
        self.worker.close.assert_called_once()
        calls = self.robot.microphone.read_since.call_count
        self.now += 14
        self.rt.tick()
        self.assertEqual(self.robot.microphone.read_since.call_count, calls)
        self.rt.rest.wake()
        wait_mode("awake")
        self.assertIsNot(self.voice.handler.tools, self.tools)
        self.assertIsNone(self.robot.microphone.read_since.call_args_list[calls].args[0])
        self.rt.tick()
        message = self.voice.handler.tools.replies.get_nowait()
        self.assertEqual(json.loads(message["content"]), {"event": "woke_up"})

    def test_object_cue_rejects_ambiguous_missing_or_stale_detections(self):
        from behavior_controllers.behaviors.detect_objects.tracks import Box
        target = Box("bottle", .25, .5, .1, .1)
        for boxes, age, reason in (([], 0, "target_unavailable"), ([target, target], 0, "ambiguous_target"),
                                    ([target], 1, "stale_detections")):
            self.objects.tracks.clear()
            self.objects.tracks.update(self.now - age, 1.5, boxes)
            with self.subTest(reason=reason):
                self.assertEqual(self.rt.start("point_at_object", {"object": "bottle"})["reason"], reason)

    def test_expired_face_and_stale_session_requests(self):
        self.face.output = FaceScene(self.now - 1.1, ((.5, .5, 1.5),))
        rejected = self.rt.start("greet_person")
        self.assertEqual(rejected["reason"], "stale_face")
        self.assertEqual(rejected["failure_phase"], "VALIDATING")
        self.assertEqual(rejected["category"], "PRECONDITION_FAILURE")
        ticket = self.voice.handler.ctx.request("acknowledge", {}, "old")
        self.voice.cancel("shutdown")
        self.rt.tick()
        self.assertEqual(ticket.receipt()["status"], "FAILED")
        self.assertIsNone(self.rt.by_name("acknowledge"))

    def test_face_event_starts_greeting_and_notifies_same_session(self):
        self.face.output = FaceScene(self.now, ((.4, .6, 1.5),))
        self.face.alerts.append(self.now)
        provider = self.rt.plan.providers["robot"]
        with patch.object(provider, "start", wraps=provider.start) as start:
            self.rt.tick()
            start.assert_any_call("greet_image", {"x": .4, "y": .6, "aspect": 1.5})
        greeting = self.rt.by_name("greet_person")
        self.assertEqual(greeting.trigger, "event")
        self.assertIsNone(greeting.parent)
        self.assertEqual(greeting.receipt()["trigger_event"], "face_alert")
        self.rt.tick()
        self.assertIs(self.rt.by_name("voice_session"), self.voice)
        self.assertEqual(json.loads(self.tools.replies.get_nowait()["content"]),
                         {"event": "face_alert", "speaker_available": True})

    def test_greeting_origin_and_loan_preflight(self):
        self.rt.start("follow_object", {"object": "bottle"})
        follow = self.rt.by_name("follow_object")
        self.face.alerts.append(self.now)
        self.rt.tick()
        self.assertEqual(list(self.rt.history.values())[-1]["reason"], "resource_busy")
        self.assertEqual(follow.phase, "RUNNING")
        self.assertEqual(self.call("volunteer", {"name": "greet_person"})["reason"], "resource_busy")
        led = self.rt.start("pulse")
        self.assertEqual(self.rt.start("greet_person")["reason"], "resource_busy")
        self.assertEqual(follow.phase, "RUNNING")
        self.rt.cancel(led["run_id"])
        self.face.output = FaceScene(self.now, ((.4, .5, 1.5), (.6, .5, 1.5)))
        self.assertEqual(self.rt.start("greet_person")["reason"], "ambiguous_face")
        self.assertEqual(follow.phase, "RUNNING")
        self.face.output = FaceScene(self.now, ((.4, .5, 1.5),))
        self.rt.start("greet_person")
        self.assertEqual(follow.phase, "SUSPENDED")

    def test_voice_acknowledgment_uses_requested_nod_count(self):
        for name in ("nod", "aim_light_at", "move_joints"):
            self.assertNotIn(name, self.rt.plan.entries)
            self.assertNotIn(name, self.voice.spec.delegates)
        reply = self.call("subtle", {"name": "acknowledge", "arguments": {"cycles": 2}, "user_requested": True})
        self.assertEqual(reply["status"], "RUNNING", reply)
        self.assertEqual(self.rt.by_name("acknowledge").handler.cycles, 2)

    def test_completed_delegation_and_dual_loans(self):
        wire = session_start(self.tools, 24000)
        self.assertNotIn("capture_frame", json.dumps(wire))
        args = {"name": "dance_gangnam", "user_requested": True}
        self.assertIsNone(self.call("a", args, status="incomplete"))
        self.assertIsNone(self.rt.by_name("dance_gangnam"))
        follow = self.call("follow", {"name": "follow_object", "arguments": {"object": "bottle"}})
        song = self.call("song", args)
        self.assertEqual(song["status"], "RUNNING")
        self.assertIsNone(self.call("song", args))
        receipt = self.rt.get(song["run_id"])
        self.assertIsNone(receipt["parent_run_id"])
        self.assertEqual(receipt["source_run_id"], self.voice.id)
        self.assertEqual(receipt["call_id"], "song")
        self.assertEqual(self.rt.get(follow["run_id"])["phase"], "SUSPENDED")
        self.assertEqual(self.voice.phase, "SUSPENDED")
        self.robot.speaker.stream.return_value.cancel.assert_called_once()
        self.voice.handler.audio.take_input()
        self.face.alerts.append(self.now)
        self.rt.tick()
        self.rt.tick()
        self.assertTrue(self.voice.handler.audio.take_input())
        replies = list(self.tools.replies.queue)
        notice, = [r for r in replies if "face_alert" in r.get("content", "")]
        self.assertFalse(json.loads(notice["content"])["speaker_available"])
        self.rt.cancel(song["run_id"])
        self.rt.tick()
        self.assertEqual(self.voice.phase, "RUNNING")
        self.assertEqual(self.rt.get(follow["run_id"])["phase"], "RUNNING")
        self.assertEqual(self.robot.speaker.stream.call_count, 2)
        self.call("stop", {"run_id": follow["run_id"]}, name="cancel_run")
        self.assertEqual(self.rt.get(follow["run_id"])["status"], "CANCELLED")

    def test_reuse_cannot_cancel_another_clients_follow(self):
        args = {"object": "bottle"}
        root = self.rt.start("follow_object", args)
        result = self.call("follow", {"name": "follow_object", "arguments": args})
        self.assertEqual(root["run_id"], result["run_id"])
        denied = self.call("stop", {"run_id": result["run_id"]}, name="cancel_run")
        self.assertEqual(denied["status"], "FAILED")
        self.assertEqual(self.rt.get(result["run_id"])["phase"], "RUNNING")
        self.assertEqual(self.call("camera", {"name": "capture_frame"})["status"], "FAILED")

    def test_idle_is_invalidated_and_yields_to_foreground(self):
        scheduler = self.rt.by_name("scheduler").handler
        stale = {"duration_s": 5, "generation": 0}
        self.rt.start("neutral")
        scheduler.ctx.emit("idle_motion_due", stale)
        self.rt.tick()
        self.assertEqual(list(self.rt.history.values())[-1]["reason"], "stale_idle_period")
        self.assertEqual(list(self.rt.history.values())[-1]["failure_phase"], "VALIDATING")
        self.now += 60
        self.face.output = FaceScene(self.now)
        self.objects.process(detector(), self.now, self.robot.camera.latest_frame()[1])
        self.rt.tick()
        idle = self.rt.by_name("idle_motion")
        self.assertEqual(idle.phase, "RUNNING")
        self.assertEqual(self.rt.start("greet_person")["reason"], "face_unavailable")
        self.assertIsNone(idle.cancel_reason)
        self.rt.start("acknowledge", {"cycles": 1})
        self.rt.tick()
        self.assertEqual(self.rt.get(idle.id)["reason"], "interrupted")
        self.assertEqual(self.rt.by_name("acknowledge").phase, "RUNNING")

    def test_greeting_rechecks_face_after_waiting_for_motion(self):
        self.now += 60
        self.face.output = FaceScene(self.now, ((.5, .5, 1.5),))
        self.objects.process(detector(), self.now, self.robot.camera.latest_frame()[1])
        self.rt.tick()
        self.assertEqual(self.rt.by_name("idle_motion").phase, "RUNNING")
        greeting = self.rt.start("greet_person")
        self.assertEqual(greeting["phase"], "ACQUIRING")
        self.face.output = FaceScene(self.now)
        self.rt.tick()
        self.assertEqual(self.rt.get(greeting["run_id"])["reason"], "face_unavailable")

    def test_sdk_schema_reuse_and_light_interrupt(self):
        spec = self.rt.plan.entries["set_light"].spec
        self.assertEqual(spec.arguments, self.rt.plan.manifests["robot"]["operations"]["set_light"]["parameters"])
        self.assertEqual(self.rt.start("set_light", {"color": "oops"})["status"], "FAILED")
        self.assertEqual(self.rt.start("blink", {"cycles": 0})["status"], "FAILED")
        blink = self.rt.start("blink", {"cycles": 2})
        self.rt.start("set_light", {"brightness": .4})
        self.rt.tick()
        self.assertEqual(self.rt.get(blink["run_id"])["reason"], "interrupted")
