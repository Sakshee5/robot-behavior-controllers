"""Exercise music search and streaming with no devices, network calls or API keys."""

import io
import json
import os
import unittest
from importlib.util import find_spec
from queue import Queue
from time import monotonic, sleep
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import numpy as np

from behavior_controllers.behaviors.detect_face.handler import FaceScene
from behavior_controllers.behaviors.detect_objects.tracks import Box
from behavior_controllers.behaviors.play_music import audius
from behavior_controllers.behaviors.play_music.player import StreamPlayer
from behavior_controllers.behaviors.play_music.worker import Worker
from behavior_controllers.schema.lifecycle import BehaviorFailure

from helpers import LaptopTestCase, music_selection

TRACK = {"id": "abc", "title": "Clouds", "artist": "Mira"}
BEHAVIOR = "behavior_controllers.behaviors.play_music.handler"


def blocked(queue):
    queue.put(("ready", None))
    sleep(30)


class ProviderTests(unittest.TestCase):
    def test_search_filters_unavailable_results_and_never_substitutes(self):
        track = {"id": "abc", "title": "Clouds", "user": {"name": "Mira"}, "is_streamable": True}
        self.assertEqual(audius.tracks([track]), [TRACK])
        self.assertEqual(audius.tracks([dict(track, **change) for change in [
            {"is_unlisted": True}, {"is_streamable": False}, {"is_stream_gated": True},
            {"is_available": False}, {"id": "../bad"}, {"is_delete": True}, {"user": {}},
        ]]), [])
        response = {"data": [track, dict(track, id="other", user={"name": "Kai"})]}
        queue = Queue()
        with patch.object(audius, "request", return_value=io.BytesIO(json.dumps(response).encode())) as request:
            audius.search(queue, "Clouds & rain")
        self.assertIn("Clouds+%26+rain", request.call_args.args[0])
        self.assertEqual(queue.get_nowait(), ("results", [TRACK, dict(TRACK, id="other", artist="Kai")]))

    def test_optional_key_and_redirects(self):
        with patch.object(audius, "build_opener") as opener, patch.dict(os.environ, {"AUDIUS_API_KEY": ""}):
            audius.request("/tracks/search")
            req = opener.return_value.open.call_args.args[0]
            self.assertNotIn("X-api-key", dict(req.header_items()))
            os.environ["AUDIUS_API_KEY"] = "private"
            audius.request("/tracks/search")
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(dict(req.header_items())["X-api-key"], "private")
        redirect = audius.SecureRedirect()
        target = redirect.redirect_request(req, None, 302, "", {}, "https://cdn.example/song")
        self.assertNotIn("private", dict(target.header_items()).values())
        with self.assertRaises(ValueError):
            redirect.redirect_request(req, None, 302, "", {}, "http://cdn.example/song")

    def test_provider_errors_are_sanitized(self):
        for error, reason in [(TimeoutError("token"), "audius_timeout"),
                              (HTTPError("secret", 429, "token", {}, None), "audius_rate_limited"),
                              (ValueError("token"), "invalid_audius_response")]:
            queue = Queue()
            with patch.object(audius, "request", side_effect=error):
                audius.search(queue, "Clouds")
            self.assertEqual(queue.get_nowait(), ("error", reason))
        with patch.object(audius, "request", return_value=io.BytesIO(b"broken")):
            audius.stream(queue, "abc", 48000)
        self.assertEqual(queue.get_nowait(), ("error", "music_decode_failed"))

    def test_decode_resamples_generated_mp3_in_bounded_chunks(self):
        import av
        data = io.BytesIO()
        with av.open(data, "w", format="mp3") as output:
            audio = output.add_stream("mp3", rate=44100)
            samples = np.sin(np.arange(22050) * .04).astype(np.float32).reshape(1, -1) * .2
            frame = av.AudioFrame.from_ndarray(samples, format="flt", layout="mono")
            frame.sample_rate = 44100
            for packet in audio.encode(frame) + audio.encode(None):
                output.mux(packet)
        data.seek(0)
        chunks = list(audius.decode(data, 48000))
        self.assertTrue(all(0 < len(x) <= 4800 and x.ndim == 1 and x.dtype == np.float32 for x in chunks))
        self.assertAlmostEqual(sum(map(len, chunks)), 24000, delta=100)
        self.assertGreater(np.max(np.concatenate(chunks)), .05)

    def test_stop_interrupts_blocked_worker(self):
        worker = Worker(blocked)
        try:
            self.assertEqual(worker.queue.get(timeout=10), ("ready", None))
        finally:
            start = monotonic()
            worker.close()
        self.assertLess(monotonic() - start, 3)
        with self.assertRaises(ValueError):
            worker.process.is_alive()


class StreamPlayerTests(unittest.TestCase):
    def test_multiple_pauses_during_decode_and_drain(self):
        samples = np.arange(11, dtype=np.float32) / 11
        worker = MagicMock()
        worker.read.side_effect = [("samples", samples[:7]), ("samples", samples[7:]), ("end", None)]
        now = 0
        player = StreamPlayer(worker, 20, lambda: now, 15)
        played = []
        for frames, sealed in ((4, False), (3, True), (4, True)):
            player.open()
            stream = MagicMock()
            stream.poll.return_value = dict(status="running", rendered_frames=0, queued_frames=0,
                                            available_frames=10)
            for _ in range(3):
                player.poll(stream)
            self.assertEqual(stream.finish.called, sealed)
            submitted = np.concatenate([call.args[0] for call in stream.append.call_args_list])
            played.extend(submitted[:frames])
            if len(played) < len(samples):
                player.checkpoint(dict(status="cancelled", rendered_frames=frames))
                now += 30
            else:
                stream.poll.return_value = dict(status="completed", rendered_frames=frames)
                self.assertEqual(player.poll(stream), "finished")
        np.testing.assert_array_equal(played, samples)
        self.assertEqual(worker.read.call_count, 3)


@unittest.skipUnless(find_spec("robot_lamp_sdk"), "Requires the lamp adapter")
class MusicTests(LaptopTestCase):
    def setUp(self):
        super().setUp()
        self.speaker = self.robot.speaker
        self.audio = MagicMock()
        self.audio.poll.return_value = dict(status="running", available_frames=48000,
                                            queued_frames=0, rendered_frames=0)
        self.speaker.stream.return_value = self.audio
        self.rt.tick()

    def sample(self, seconds, *boxes, face=False):
        self.now += seconds
        self.face.output = FaceScene(self.now, ((.5, .5, 1.5),))
        if face:
            self.face.ctx.emit("face_alert", observed_at=self.now)
        self.objects.tracks.update(self.now, 1.5, boxes)
        self.rt.tick()
        self.assertFalse(self.rt.fault, self.rt.fault)

    def play(self, **options):
        self.selection = music_selection(self, self.rt)
        run = self.rt.start("play_music", {**self.selection, **options})
        self.assertEqual(run["status"], "RUNNING", run)
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        # Sway starts only once the speaker reports playback progress.
        self.audio.poll.return_value.update(rendered_frames=1, queued_frames=4799)
        self.sample(0)
        return run["run_id"]

    def test_stall_timeout_after_playback_starts(self):
        key = self.play(sway=False)
        self.sample(14)
        self.assertEqual(self.rt.get(key)["status"], "RUNNING")
        self.sample(1)
        self.assertEqual(self.rt.get(key)["reason"], "music_stalled")
        self.assertFalse(self.voice.handler.ctx.lent_resources)

    def test_automatic_handoffs_preserve_audio_and_mic(self):
        key = self.play()
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])
        resources = self.rt.get(key)["resources"]
        self.assertEqual(resources["held"], {"audio.output": "write", "lamp.motion": "write"})
        self.assertEqual(resources["borrowed_from"]["audio.output"]["run_id"], self.voice.id)
        self.assertEqual(self.rt.get(self.voice.id)["resources"]["lent_to"]["audio.output"]["run_id"], key)
        self.assertEqual(self.rt.start("play_music", self.selection)["reason"], "already_running")
        self.rt.start("set_light", {"brightness": .42})
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])
        self.voice.handler.audio.take_input()
        self.sample(.1, face=True)
        self.assertTrue(self.voice.handler.audio.take_input())
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        self.rt.cancel(self.rt.by_name("greet_person").id)
        book = Box("book", .4, .5, .2, .2)
        self.sample(.1, book)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])
        self.sample(.75, book)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        self.rt.cancel(self.rt.by_name("follow_object").id)
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])
        self.assertEqual(self.speaker.stream.call_count, 2)
        self.audio.cancel.assert_not_called()
        for _ in range(32):
            if self.audio.finish.called:
                break
            self.audio.poll.return_value["rendered_frames"] = sum(
                len(call.args[0]) for call in self.audio.append.call_args_list)
            self.sample(.1)
        self.audio.finish.assert_called_once()
        self.speaker.stream.return_value = MagicMock()
        self.speaker.stream.return_value.poll.return_value = {"status": "running"}
        self.audio.poll.return_value = {"status": "completed"}
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["status"], "SUCCESS")
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.assertFalse(self.rt.resources.loans)
        self.assertFalse(self.rt.get(key)["resources"]["held"])
        self.assertFalse(self.rt.get(self.voice.id)["resources"]["lent_to"])
        self.audio.cancel.assert_called_once()
        self.sample(.1)
        self.assertEqual(self.speaker.stream.call_count, 3)

    def test_dance_borrows_music_then_music_returns_to_voice(self):
        key = self.play()
        chunk = self.audio.append.call_args.args[0]
        self.audio.cancel.side_effect = lambda: self.audio.poll.return_value.update(
            status="cancelled", rendered_frames=1337)
        dance = self.rt.start("dance_gangnam")
        self.assertEqual(dance["status"], "RUNNING", dance)
        self.assertEqual(self.rt.get(key)["phase"], "SUSPENDED")
        music = self.rt.by_name("play_music").handler.ctx
        self.assertEqual(music.lent_resources, {"audio.output"})
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        self.speaker.stream.return_value = stream = MagicMock()
        stream.poll.return_value = dict(status="running", available_frames=48000,
                                        queued_frames=0, rendered_frames=0)
        self.rt.cancel(dance["run_id"])
        self.assertFalse(music.lent_resources)
        self.sample(.1)
        np.testing.assert_array_equal(stream.append.call_args.args[0][:100], chunk[1337:1437])
        stream.poll.return_value.update(rendered_frames=1, queued_frames=len(chunk) - 1338)
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        self.rt.cancel(key)
        self.assertFalse(self.voice.handler.ctx.lent_resources)

    def test_busy_motion_and_stop(self):
        self.sample(.1, Box("bottle", .3, .4, .2, .2))
        follow = self.rt.start("follow_object", {"object": "bottle"})
        key = self.play()
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        self.rt.cancel(follow["run_id"])
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])
        self.rt.cancel(key)
        self.rt.cancel(key)
        self.audio.cancel.assert_called_once()
        self.assertFalse(self.rt.resources.loans)
        self.assertIsNone(self.robot.state()["motion"])

    def test_optional_failure_suppressed_until_end(self):
        with patch.object(self.robot.capabilities["sway"], "start", side_effect=ValueError("busy")) as start:
            key = self.play()
            self.sample(.1)
            self.sample(.1)
            start.assert_called_once()
        self.assertIn("sway", self.rt.get(key)["resources"]["optional_errors"])
        self.audio.cancel.assert_not_called()

    def test_unconfirmed_stop_never_returns_speaker(self):
        key = self.play(sway=False)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        self.audio.cancel.side_effect = RuntimeError("stuck speaker")
        self.rt.cancel(key)
        self.rt.tick()
        self.assertTrue(self.rt.fault)
        self.assertIn("audio.output", self.rt.resources.unsafe_outputs)
        self.assertEqual(self.speaker.stream.call_count, 2)

    def test_rest_stops_music(self):
        key = self.play()
        self.rt.start("rest", {"duration_s": 2})
        self.rt.tick()
        self.assertEqual(self.rt.get(key)["status"], "CANCELLED")
        self.assertFalse(self.rt.resources.loans)
        self.audio.cancel.assert_called_once()

    def test_shutdown_stops_music(self):
        self.play()
        self.rt.close()
        self.audio.cancel.assert_called_once()
        self.assertFalse(self.rt.resources.loans)
        self.assertFalse(any(self.rt.resources.snapshot().values()))

    def test_unknown_selection_leaves_voice_alone(self):
        bad = self.rt.start("play_music", {"search_id": "bad", "track_id": "abc"})
        self.assertEqual(bad["reason"], "result_unavailable")
        self.assertFalse(self.voice.handler.ctx.lent_resources)

    def test_selection_requires_the_correct_producer_and_track(self):
        other = self.rt.start("list_reminders", {})
        self.assertEqual(other["status"], "SUCCESS")
        wrong = self.rt.start("play_music", {"search_id": other["run_id"], "track_id": "abc"})
        self.assertEqual(wrong["reason"], "result_unavailable")
        selection = music_selection(self, self.rt)
        mismatch = self.rt.start("play_music", {**selection, "track_id": "xyz"})
        self.assertEqual(mismatch["reason"], "invalid_selection")
        self.rt.history.pop(selection["search_id"])
        self.assertEqual(self.rt.start("play_music", selection)["reason"], "result_unavailable")
        self.assertFalse(self.voice.handler.ctx.lent_resources)

    def test_playback_requires_both_selection_ids(self):
        for args in ({}, {"track_id": "abc"}, {"search_id": "search"}, {"demo": True}):
            with self.subTest(args=args):
                self.assertEqual(self.rt.start("play_music", args)["category"], "VALIDATION_FAILURE")
        self.assertFalse(self.voice.handler.ctx.lent_resources)

    @patch(BEHAVIOR + ".Worker")
    def test_buffering_stop_timeout_and_error_release_loan(self, worker):
        search = worker.return_value
        search.read.return_value = ("results", [TRACK])
        result = self.rt.start("search_music", {"query": "Clouds"})
        args = {"search_id": result["run_id"], "track_id": "abc"}
        for reason in ("cancelled", "music_stalled", "music_decode_failed", "audius_timeout"):
            with self.subTest(reason=reason):
                worker.return_value = source = MagicMock()
                source.read.return_value = None
                self.speaker.stream.return_value = sink = MagicMock()
                sink.poll.return_value = dict(status="running", available_frames=48000,
                                              queued_frames=0, rendered_frames=0)
                key = self.rt.start("play_music", args)["run_id"]
                self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
                if reason == "cancelled":
                    self.rt.cancel(key)
                elif reason == "music_stalled":
                    self.sample(15)
                else:
                    source.read.side_effect = BehaviorFailure(reason)
                    self.sample(.1)
                self.assertEqual(self.rt.get(key)["reason"], reason)
                self.assertFalse(self.voice.handler.ctx.lent_resources)
                self.assertFalse(self.rt.resources.loans)
                source.close.assert_called_once()
                sink.cancel.assert_called_once()
                self.speaker.stream.return_value = MagicMock()
                self.speaker.stream.return_value.poll.return_value = {"status": "running"}
                self.sample(.1)
                sink.append.assert_not_called()

    @patch(BEHAVIOR + ".Worker")
    def test_search_stop_stream_buffer_recovery_and_drain(self, worker):
        search = worker.return_value
        search.read.return_value = None
        pending = self.rt.start("search_music", {"query": "Rain"})
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.rt.cancel(pending["run_id"])
        search.close.assert_called_once()
        search.read.return_value = ("results", [TRACK])
        result = self.rt.start("search_music", {"query": "Clouds"})
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.assertEqual(result["result"]["tracks"], [TRACK])
        sink = MagicMock()
        self.speaker.stream.return_value = sink
        state = dict(status="running", available_frames=5, queued_frames=0, rendered_frames=0)
        sink.poll.return_value = state
        worker.return_value = source = MagicMock()
        source.read.side_effect = [None, ("samples", np.zeros(8, np.float32)), None, ("end", None)]
        key = self.rt.start("play_music", {"search_id": result["run_id"], "track_id": "abc"})["run_id"]
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        self.sample(.1)
        self.assertEqual(len(sink.append.call_args.args[0]), 5)
        state.update(rendered_frames=2, queued_frames=3)
        self.sample(.1)
        self.assertEqual(len(sink.append.call_args.args[0]), 3)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])
        state.update(queued_frames=0)
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        state.update(rendered_frames=8)
        self.sample(.1)
        sink.finish.assert_called_once()
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        state.update(status="completed")
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["status"], "SUCCESS")
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        source.close.assert_called_once()
