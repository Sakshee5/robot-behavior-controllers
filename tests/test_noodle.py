"""Cross-behavior tests with a simulated body, deterministic clock and no live devices."""

import asyncio
import base64
import json
import os
import unittest
from importlib.util import find_spec
from threading import Event
from unittest.mock import MagicMock, patch

import numpy as np
from helpers import MUSIC_WORKER, LaptopTestCase, detector, music_selection

from behavior_controllers.behaviors.detect_face.handler import FaceScene
from behavior_controllers.behaviors.detect_objects.encounters import ObjectEncounters
from behavior_controllers.behaviors.detect_objects.tracks import Box, ObjectTracks
from behavior_controllers.behaviors.helpers.encounter import Encounter
from behavior_controllers.behaviors.helpers.voice.audio import VoiceAudio
from behavior_controllers.behaviors.voice_session_live.live import (
    LiveWorker,
    converse,
    session_start,
)
from behavior_controllers.behaviors.voice_session_live.tools import BehaviorTools

BOOK = Box("book", .4, .5, .2, .2)
SECOND_BOOK = Box("book", .8, .5, .2, .2)
BOTTLE = Box("bottle", .3, .4, .2, .2)


class ObservationTests(unittest.TestCase):
    def test_object_priority_and_observed_absence(self):
        tracks = ObjectTracks()
        policy = ObjectEncounters(["book", "bottle"], .75, 3)

        def observe(stamp, *boxes):
            tracks.update(stamp, 1.5, boxes)
            return policy.observe(tracks.scene)

        self.assertIsNone(observe(0, BOTTLE, BOOK))
        self.assertIsNone(observe(.5, BOTTLE, BOOK))
        self.assertEqual(observe(.75, BOTTLE, BOOK), "book")
        # Neither a changed track ID nor ambiguity ends the encounter.
        self.assertIsNone(observe(1, SECOND_BOOK))
        self.assertIsNone(observe(2, SECOND_BOOK, BOOK))
        self.assertIsNone(observe(3, SECOND_BOOK))
        self.assertIsNone(observe(4, SECOND_BOOK))
        for stamp in (5, 6, 6, 9, 10):
            self.assertIsNone(observe(stamp))
        self.assertIsNone(observe(11, BOOK))
        self.assertIsNone(observe(12, BOOK))
        for stamp in (13, 14, 15, 16):
            self.assertIsNone(observe(stamp))
        self.assertIsNone(observe(17, BOOK))
        self.assertIsNone(observe(19, BOOK))
        self.assertEqual(observe(19.75, BOOK), "book")

    def test_voice_requires_a_key_at_startup(self):
        with patch.dict(os.environ, OPENAI_API_KEY=""), self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
            LiveWorker(MagicMock(), MagicMock()).start()

    def test_live_handshake_and_duplex_audio(self):
        audio = VoiceAudio(48000, 48000)
        tools = BehaviorTools(MagicMock(commands=lambda: {}), "a robot", "expressive")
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

        with patch("behavior_controllers.behaviors.voice_session_live.live.connect") as connect:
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
class LaptopTests(LaptopTestCase):
    def setUp(self):
        super().setUp()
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

    @patch(MUSIC_WORKER)
    def test_voice_search_waits_for_results_then_plays_selected_track_and_stops(self, worker):
        tracks = [{"id": "one", "title": "Clouds", "type": "track", "subtitle": "Mira"},
                  {"id": "two", "title": "Clouds", "type": "track", "subtitle": "Kai"}]
        search = worker.return_value
        search.read.return_value = None
        query = {"name": "search_music", "arguments": {"query": "Clouds"}, "wait_for_completion": True}
        self.assertIsNone(self.call("find", query))
        run = self.rt.by_name("search_music")
        self.assertIsNotNone(run)
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.assertTrue(self.tools.replies.empty())

        search.read.return_value = ("results", tracks)
        self.rt.tick()
        self.rt.tick()
        reply = self.tools.replies.get_nowait()
        self.assertEqual(reply["type"], "response.item.create")
        self.assertEqual(reply["item"]["call_id"], "find")
        receipt = json.loads(reply["item"]["output"])
        self.assertEqual(receipt["status"], "SUCCESS")
        self.assertEqual(receipt["run_id"], run.id)
        self.assertEqual(receipt["result"]["items"], tracks)
        self.assertEqual(self.tools.replies.get_nowait(), {"type": "response.create"})
        self.assertTrue(self.tools.replies.empty())
        self.assertIsNone(self.rt.by_name("play_music"))
        self.assertFalse(self.voice.handler.ctx.lent_resources)

        play = {"name": "play_music",
                "arguments": {"source": "selection", "search_id": run.id, "item_id": "two", "sway": False}}
        worker.return_value = source = MagicMock()
        source.read.return_value = None
        song = self.call("play", play)
        self.assertEqual(song["status"], "RUNNING", song)
        self.assertEqual(worker.call_args.args[1], tracks[1])
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        self.assertFalse(self.rt.by_name("play_music").handler.sway)
        source.read.return_value = ("playing", None)
        source.control.return_value.result.return_value = {"action": "volume", "volume": 52}
        volume = self.call("louder", {"name": "control_music", "arguments": {"action": "volume", "delta": 10},
                                      "wait_for_completion": True})
        self.assertEqual(volume["result"], {"action": "volume", "volume": 52})
        source.control.assert_called_once_with({"action": "volume", "delta": 10})
        self.assertEqual(self.rt.by_name("play_music").id, song["run_id"])
        source.close.assert_not_called()
        self.voice.handler.audio.take_input()
        self.rt.tick()
        self.assertTrue(self.voice.handler.audio.take_input())
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        self.call("stop", {"run_id": song["run_id"]}, name="cancel_run")
        self.assertEqual(self.rt.get(song["run_id"])["status"], "CANCELLED")
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        source.close.assert_called_once()

    @patch(MUSIC_WORKER)
    def test_voice_can_cancel_a_pending_search(self, worker):
        worker.return_value.read.return_value = None
        find = {"name": "search_music", "arguments": {"query": "Rain"}, "wait_for_completion": True}
        with patch.object(self.tools, "commentary", wraps=self.tools.commentary) as notify:
            self.assertIsNone(self.call("find", find))
        run = self.rt.by_name("search_music")
        pending = notify.call_args.args[0]
        self.assertEqual(pending["run_id"], run.id)
        self.call("stop", {"run_id": pending["run_id"]}, name="cancel_run")
        self.assertEqual(self.rt.get(run.id)["status"], "CANCELLED")
        worker.return_value.close.assert_called_once()
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.assertIsNone(self.rt.by_name("play_music"))

    @patch(MUSIC_WORKER)
    def test_voice_pauses_resumes_and_stops_studio_music(self, worker):
        song = self.rt.start("play_music", music_selection(self, self.rt, worker))
        key = song["run_id"]
        source = worker.return_value

        def control(options):
            source.read.return_value = ("control_result", options)
            reply = MagicMock()
            reply.result.return_value = options
            return reply

        source.control.side_effect = control
        for action, phase in (("pause", "SUSPENDED"), ("resume", "RUNNING")):
            result = self.call(action, {"name": "control_music", "arguments": {"action": action},
                                        "wait_for_completion": True})
            self.assertEqual(result["result"], {"action": action})
            self.assertEqual(self.rt.get(key)["phase"], phase)
            self.assertEqual(self.voice.handler.audio.enabled, action == "pause")
            source.read.return_value = None
        self.assertEqual(self.call("stop", {"run_id": key}, name="cancel_run")["status"], "CANCELLED")
        source.close.assert_called_once()

    def test_planner_receives_descriptions_and_arguments_for_all_enabled_commands(self):
        tools = session_start(self.tools, 24000)["session"]["delegation"]["responses"]["tools"]
        variants = next(tool for tool in tools if tool["name"] == "run_behavior")["parameters"]["anyOf"]
        by_name = {v["properties"]["name"]["enum"][0]: v["properties"] for v in variants}
        commands = self.rt.requests.commands(self.voice)
        self.assertCountEqual(by_name, commands)
        for name, spec in commands.items():
            with self.subTest(name=name):
                self.assertTrue(spec.description.strip())
                self.assertEqual(by_name[name]["name"]["description"], spec.description)
                self.assertEqual(by_name[name]["arguments"], spec.interface.arguments)

    @patch(MUSIC_WORKER)
    def test_voice_plays_liked_collection_without_search(self, worker):
        worker.return_value.read.return_value = ("playing", None)
        song = self.call("liked", {"name": "play_music", "arguments": {
            "source": "liked", "shuffle": True, "limit": 10,
        }})
        self.assertEqual(song["status"], "RUNNING", song)
        self.assertEqual(worker.call_count, 1)
        self.assertEqual(worker.call_args.args[1:], (
            None, {"source": "liked", "shuffle": True, "limit": 10, "repeat": "off"},
        ))
        self.call("stop", {"run_id": song["run_id"]}, name="cancel_run")
        worker.return_value.close.assert_called_once()

    def test_reminder_cue_uses_the_scene_at_delivery(self):
        self.rt.ready_producer("scheduler").output.clock = lambda: 1800000000 + self.now
        self.sample(0)
        cue = {"type": "point_at_object", "object": "potted plant"}
        args = {"message": "Check the soil", "schedule": {"type": "once", "after_s": 10}, "cue": cue}
        reply = self.call("schedule", {"name": "set_reminder", "arguments": args})
        self.assertEqual(reply["status"], "SUCCESS", reply)
        self.assertEqual(reply["result"]["cue"], cue)
        self.assertIsNone(self.rt.by_name("point_at_object"))

        self.sample(10, BOTTLE, Box("potted plant", .7, .4, .2, .2))
        self.rt.tick()
        self.assertEqual(self.rt.by_name("point_at_object").arguments["object"], cue["object"])
        notice, = [r for r in self.tools.replies.queue if "reminder_due" in r.get("content", "")]
        self.assertEqual(json.loads(notice["content"]), {"event": "reminder_due", "message": args["message"]})

    def test_reminder_without_cue_never_acts_on_the_message(self):
        self.rt.ready_producer("scheduler").output.clock = lambda: 1800000000 + self.now
        args = {"message": "Point at the bottle", "schedule": {"type": "once", "after_s": 10}}
        reply = self.call("speech", {"name": "set_reminder", "arguments": args})
        self.assertEqual(reply["status"], "SUCCESS", reply)
        self.assertNotIn("cue", reply["result"])
        self.sample(10, BOTTLE)
        self.rt.tick()
        self.assertIsNone(self.rt.by_name("point_at_object"))
        notice, = [r for r in self.tools.replies.queue if "reminder_due" in r.get("content", "")]
        self.assertEqual(json.loads(notice["content"])["message"], args["message"])

    def test_water_reminder_notifies_voice_while_follow_owns_motion(self):
        self.rt.ready_producer("scheduler").output.clock = lambda: 1800000000 + self.now
        values = {"name": "set_reminder", "arguments": {
            "message": "Water break", "schedule": {"type": "interval", "every_s": 7200},
            "cue": {"type": "point_at_object", "object": "bottle"}}}
        registered = self.call("schedule", values)
        self.assertEqual(registered["status"], "SUCCESS", registered)
        self.rt.start("follow_object", {"object": "bottle"})
        self.rt.ready_producer("scheduler").output.clock = lambda: 1800000000 + self.now + 7200
        self.rt.tick()
        self.rt.tick()
        self.assertEqual(self.rt.by_name("follow_object").phase, "RUNNING")
        self.assertIsNone(self.rt.by_name("point_at_object"))
        notice, = [r for r in self.tools.replies.queue if "reminder_due" in r.get("content", "")]
        self.assertEqual(json.loads(notice["content"])["message"], "Water break")
        self.assertEqual(self.call("cancel", {"name": "cancel_reminder",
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
        self.call("nap", args)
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

    def sample(self, elapsed, *boxes, face_alert=False):
        self.now += elapsed
        self.face.output = FaceScene(self.now, ((.4, .6, 1.5),))
        if face_alert:
            self.face.ctx.emit("face_alert", observed_at=self.now)
        self.objects.tracks.update(self.now, 1.5, boxes)
        self.rt.tick()
        self.assertFalse(self.rt.fault, self.rt.fault)

    def test_only_one_book_triggers_follow_and_voice_once(self):
        self.sample(.1, BOTTLE)
        self.sample(.9, BOTTLE)
        self.sample(.1, BOOK)
        self.sample(.5, BOOK, SECOND_BOOK)
        self.sample(.8, BOOK, SECOND_BOOK)
        self.sample(.1, BOOK)
        self.sample(.5, BOOK)
        self.assertIsNone(self.rt.by_name("follow_object"))
        provider = self.rt.plan.providers["robot"]
        with patch.object(provider, "start", wraps=provider.start) as start:
            self.sample(.25, BOOK)
            start.assert_any_call("look_at", {"x": .4, "y": .5, "aspect": 1.5})
        follow = self.rt.by_name("follow_object")
        self.assertEqual(follow.origin["trigger_event"], "object_alert")
        self.assertEqual(follow.arguments, {"object": "book"})
        self.assertTrue(self.tools.replies.empty())
        self.sample(.25, BOOK)
        self.sample(.25, BOOK)
        self.assertEqual(json.loads(self.tools.replies.get_nowait()["content"]), {
            "event": "object_follow_started", "payload": {"object": "book"}, "behavior": "follow_object",
            "description": follow.spec.communication.emits["object_follow_started"]["description"],
            "run_id": follow.id, "speaker_available": True})
        self.sample(.25)
        self.sample(.25, BOOK)
        self.sample(.75, BOOK)
        self.assertIs(self.rt.by_name("follow_object"), follow)
        self.sample(.25, BOOK, SECOND_BOOK)
        self.assertEqual(self.rt.get(follow.id)["reason"], "ambiguous_target")
        self.sample(.25, SECOND_BOOK)
        self.sample(.75, SECOND_BOOK)
        self.assertIsNone(self.rt.by_name("follow_object"))
        self.assertTrue(self.tools.replies.empty())

    def test_ambiguity_between_controller_ticks_resets_book_dwell(self):
        self.sample(.25, BOOK)
        model = MagicMock()
        frame = self.robot.camera.latest_frame()[1]
        for elapsed, boxes in ((.5, [BOOK, SECOND_BOOK]), (.25, [BOOK])):
            self.now += elapsed
            model.detect.return_value = boxes
            self.objects.process(model, self.now, frame)
        self.rt.tick()
        self.assertIsNone(self.rt.by_name("follow_object"))
        self.sample(.75, BOOK)
        self.assertIsNotNone(self.rt.by_name("follow_object"))

    def test_stale_book_and_expired_voice_notice(self):
        self.sample(.25, BOOK)
        self.now += 1.5
        self.objects.tracks.update(self.now - .75, 1.5, [BOOK])
        self.rt.tick()
        self.assertIsNone(self.rt.by_name("follow_object"))
        self.sample(.125, BOOK)
        self.assertIsNone(self.rt.by_name("follow_object"))
        self.sample(.75, BOOK)
        self.worker.connected.is_set.return_value = False
        for _ in range(4):
            self.sample(.5, BOOK)
        self.worker.connected.is_set.return_value = True
        self.sample(.25, BOOK)
        self.assertIsNotNone(self.rt.by_name("follow_object"))
        self.assertTrue(self.tools.replies.empty())

    def test_voice_stops_automatic_follow_until_book_leaves_and_returns(self):
        self.sample(.25, BOOK)
        self.sample(.75, BOOK)
        follow = self.rt.by_name("follow_object")
        stop = {"run_id": follow.id}
        self.call("stop", stop, name="cancel_run")
        self.assertEqual(self.rt.get(follow.id)["status"], "CANCELLED")
        self.sample(.25, BOOK)
        self.sample(.75, BOOK)
        self.assertIsNone(self.rt.by_name("follow_object"))
        for _ in range(4):
            self.sample(1)
        self.sample(.25, BOOK)
        self.sample(.75, BOOK)
        self.assertNotEqual(self.rt.by_name("follow_object").id, follow.id)

    def face_notice(self):
        schema = self.rt.by_name("detect_face").spec.communication.emits["face_alert"]
        return {"event": "face_alert", "speaker_available": True, "payload": {},
                "description": schema["description"]}

    def test_simultaneous_face_and_book_greet_first_then_follow(self):
        self.sample(.25, BOOK)
        self.sample(.75, BOOK, face_alert=True)
        greeting = self.rt.by_name("greet_person")
        self.assertEqual(greeting.origin["trigger_event"], "face_alert")
        self.sample(.125, BOOK)
        self.assertIsNone(self.rt.by_name("follow_object"))
        self.assertEqual(json.loads(self.tools.replies.get_nowait()["content"]),
                         self.face_notice())
        self.rt.cancel(greeting.id)
        self.sample(.125, BOOK)
        self.assertEqual(self.rt.by_name("follow_object").arguments, {"object": "book"})

    def test_failed_aim_is_silent(self):
        self.sample(.25, BOOK)
        with patch.object(self.rt.plan.providers["robot"], "start", side_effect=ValueError("aim failed")):
            self.sample(.75, BOOK)
        self.assertEqual(list(self.rt.history.values())[-1]["status"], "FAILED")
        self.sample(.25, BOOK)
        self.sample(.25, BOOK)
        self.assertTrue(self.tools.replies.empty())

    def test_face_detector_still_greets_once_through_profile_and_rearms(self):
        model = MagicMock()
        frontal = ((.4, .6, 1.5),)

        def observe(elapsed, targets=(), present=False):
            self.now += elapsed
            self.objects.tracks.update(self.now, 1.5, [])
            model.classify.return_value = (targets, present or bool(targets))
            self.face.process(model, self.now, None)
            self.rt.tick()
            self.rt.tick()

        observe(.25, frontal)
        observe(.25, frontal)
        self.assertIsNone(self.rt.by_name("greet_person"))
        observe(.25, frontal)
        self.rt.cancel(self.rt.by_name("greet_person").id)
        for _ in range(4):
            observe(1, present=True)
        observe(.25, frontal)
        observe(.5, frontal)
        self.assertIsNone(self.rt.by_name("greet_person"))
        for _ in range(4):
            observe(1)
        observe(.25, frontal)
        observe(.5, frontal)
        self.assertIsNotNone(self.rt.by_name("greet_person"))
        notices = [json.loads(reply["content"]) for reply in self.tools.replies.queue]
        self.assertEqual(notices, [self.face_notice()] * 2)

    def test_face_event_starts_greeting_and_notifies_same_session(self):
        self.face.output = FaceScene(self.now, ((.4, .6, 1.5),))
        self.face.ctx.emit("face_alert", observed_at=self.now)
        provider = self.rt.plan.providers["robot"]
        with patch.object(provider, "start", wraps=provider.start) as start:
            self.rt.tick()
            start.assert_any_call("greet_image", {"x": .4, "y": .6, "aspect": 1.5})
        greeting = self.rt.by_name("greet_person")
        self.assertEqual(greeting.trigger, "event")
        self.assertIsNone(greeting.parent)
        self.assertEqual(greeting.receipt()["trigger_event"], "face_alert")
        self.rt.tick()
        self.assertIs(self.rt.by_name("voice_session_live"), self.voice)
        self.assertEqual(json.loads(self.tools.replies.get_nowait()["content"]),
                         self.face_notice())

    def test_greeting_origin_and_loan_preflight(self):
        self.rt.start("follow_object", {"object": "bottle"})
        follow = self.rt.by_name("follow_object")
        self.face.ctx.emit("face_alert", observed_at=self.now)
        self.rt.tick()
        self.assertEqual(list(self.rt.history.values())[-1]["reason"], "resource_busy")
        self.assertEqual(follow.phase, "RUNNING")
        led = self.rt.start("pulse")
        self.assertEqual(self.rt.start("greet_person")["reason"], "resource_busy")
        self.assertEqual(follow.phase, "RUNNING")
        self.rt.cancel(led["run_id"])
        self.face.output = FaceScene(self.now, ((.4, .5, 1.5), (.6, .5, 1.5)))
        self.assertEqual(self.rt.start("greet_person")["reason"], "ambiguous_face")
        self.assertEqual(follow.phase, "RUNNING")
        self.face.output = FaceScene(self.now, ((.4, .5, 1.5),))
        greeting = self.call("greet", {"name": "greet_person"})
        self.assertEqual(greeting["trigger"], "delegated")
        self.assertEqual(follow.phase, "SUSPENDED")

    def test_voice_acknowledgment_uses_requested_nod_count(self):
        for name in ("nod", "look_at", "move_joints"):
            self.assertNotIn(name, self.rt.plan.entries)
            self.assertNotIn(name, self.voice.entry.delegates)
        reply = self.call("subtle", {"name": "acknowledge", "arguments": {"cycles": 2}})
        self.assertEqual(reply["status"], "RUNNING", reply)
        self.assertEqual(self.rt.by_name("acknowledge").handler.cycles, 2)

    def test_completed_delegation_and_dual_loans(self):
        wire = session_start(self.tools, 24000)
        self.assertNotIn("capture_frame", json.dumps(wire))
        args = {"name": "dance_gangnam"}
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
        tracking = self.rt.by_name("follow_object").handler.ctx
        self.assertEqual(tracking.lent_resources, {"lamp.motion"})
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        self.robot.speaker.stream.return_value.cancel.assert_called_once()
        self.voice.handler.audio.take_input()
        self.face.ctx.emit("face_alert", observed_at=self.now)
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
        self.assertFalse(tracking.lent_resources)
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.assertEqual(self.robot.speaker.stream.call_count, 2)
        self.call("stop", {"run_id": follow["run_id"]}, name="cancel_run")
        self.assertEqual(self.rt.get(follow["run_id"])["status"], "CANCELLED")

    def test_voice_cannot_reuse_follow_interrupted_in_the_same_batch(self):
        args = {"object": "bottle"}
        first = self.rt.start("follow_object", args)
        ctx = self.voice.handler.ctx
        neutral = ctx.request("neutral", {}, "one", authority="explicit")
        follow = ctx.request("follow_object", args, "two", authority="explicit")
        self.rt.tick()
        self.assertEqual(neutral.receipt()["phase"], "ACQUIRING")
        self.assertNotEqual(follow.receipt()["run_id"], first["run_id"])
        self.assertEqual(follow.receipt()["reason"], "already_running")
        self.rt.tick()
        self.assertEqual(self.rt.get(first["run_id"])["reason"], "interrupted")

    def test_voice_can_stop_reused_studio_follow(self):
        args = {"object": "bottle"}
        root = self.rt.start("follow_object", args)
        result = self.call("follow", {"name": "follow_object", "arguments": args})
        self.assertEqual(root["run_id"], result["run_id"])
        self.assertTrue(result["reused"])
        stop = self.call("stop", {"run_id": result["run_id"]}, name="cancel_run")
        self.assertEqual(stop["status"], "CANCELLED")
        self.assertEqual(self.rt.get(root["run_id"])["status"], "CANCELLED")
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
        self.assertEqual(spec.interface.arguments, self.rt.plan.manifests["robot"]["operations"]["set_light"]["parameters"])
        self.assertEqual(self.rt.start("set_light", {"color": "oops"})["status"], "FAILED")
        self.assertEqual(self.rt.start("blink", {"cycles": 0})["status"], "FAILED")
        blink = self.rt.start("blink", {"cycles": 2})
        self.rt.start("set_light", {"brightness": .4})
        self.rt.tick()
        self.assertEqual(self.rt.get(blink["run_id"])["reason"], "interrupted")
