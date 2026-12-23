"""Exercise music search and Spotify playback with no devices, network calls or API keys."""

import json
import os
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from unittest.mock import MagicMock, call, patch

from helpers import MUSIC_WORKER, LaptopTestCase, music_selection
from spotipy import SpotifyException
from websockets.sync.server import serve

from behavior_controllers.behaviors.detect_face.handler import FaceScene
from behavior_controllers.behaviors.detect_objects.tracks import Box
from behavior_controllers.behaviors.helpers.music import provider
from behavior_controllers.behaviors.helpers.music.spotify import (
    auth,
    catalog,
    options,
    soloist,
)
from behavior_controllers.behaviors.helpers.music.worker import Worker
from behavior_controllers.schema.lifecycle import BehaviorFailure

TRACK = {"id": "abc", "title": "Clouds", "type": "track", "subtitle": "Mira"}


def state(track="abc", status="playing", active=True, context=""):
    return {"type": "playback_state", "item": {"uri": "spotify:track:" + track},
            "context": {"uri": context}, "status": status, "is_active": active}


def blocked(channel, *args):
    channel.send(("fetching", None))
    sleep(30)


def controlled(channel):
    channel.send(("request_start", None))
    if channel.recv() != "start":
        return
    channel.send(("playing", None))
    if channel.recv() == "pause":
        channel.send(("paused", None))
        if channel.recv() == "resume":
            channel.send(("playing", None))
    if channel.recv() == "stop":
        channel.send(("end", None))


class ProviderTests(unittest.TestCase):
    def test_search_filters_and_preserves_distinct_recordings(self):
        track = {"id": "abc", "name": "Clouds", "artists": [{"name": "Mira"}]}
        items = [dict(track, **change) for change in [
            {"is_local": True}, {"is_playable": False}, {"restrictions": {"reason": "market"}},
            {"id": "../bad"}, {"artists": []}, {"name": None},
        ]]
        items.extend([track, track, dict(track, id="other", artists=[{"name": "Kai"}, {"name": "Mira"}])])
        channel = MagicMock()
        with patch.object(catalog, "client") as client:
            client.return_value.search.return_value = {"tracks": {"items": items}}
            catalog.search(channel, "track", {"query": "Clouds & rain"})
            client.return_value.search.assert_called_once_with(q="Clouds & rain", type="track", limit=8)
        channel.send.assert_called_once_with(("results", [TRACK, dict(TRACK, id="other", subtitle="Kai, Mira")]))

    def test_my_playlists_filters_across_pages(self):
        with patch.object(catalog, "client") as client:
            api = client.return_value
            api.current_user_playlists.side_effect = [
                {"items": [{"id": "a", "name": "Old"}], "next": "another page"},
                {"items": [{"id": "b", "name": "Road Trips", "owner": {"display_name": "Me"}}]},
            ]
            self.assertEqual(catalog.lookup("my_playlists", query="road"), [
                {"id": "b", "title": "Road Trips", "type": "playlist", "subtitle": "Me"},
            ])
            self.assertEqual(api.current_user_playlists.call_count, 2)

    def test_collections_use_the_right_endpoint(self):
        raw = {"id": "abc", "name": "Clouds", "artists": [{"name": "Mira"}]}
        with patch.object(catalog, "client") as client:
            api = client.return_value
            api.current_user_top_tracks.return_value = {"items": [raw]}
            api.current_user_saved_tracks.return_value = {"items": [{"track": raw}]}
            api.current_user_recently_played.return_value = {"items": [{"track": raw}, {"track": raw}]}
            for source in ("liked", "top_tracks", "recently_played"):
                self.assertEqual(soloist.targets(None, {"source": source, "limit": 5, "shuffle": False,
                                                        "time_range": "short_term"}), ["spotify:track:abc"])
            api.current_user_top_tracks.assert_called_once_with(limit=5, time_range="short_term")
            api.current_user_saved_tracks.assert_called_once_with(limit=5)
            api.current_user_recently_played.assert_called_once_with(limit=5)

    def test_collection_defaults_reach_provider(self):
        with patch.object(catalog, "client") as client:
            top = client.return_value.current_user_top_tracks
            top.return_value = {"items": [{"id": "a", "name": "Title", "artists": [{"name": "Me"}]}]}
            soloist.targets(None, {"source": "top_tracks", "shuffle": False})
            top.assert_called_once_with(limit=options.PLAY_LIMIT, time_range=options.DEFAULT_PERIOD)

    def test_missing_config_or_login_never_prompts_from_worker(self):
        channel = MagicMock()
        with patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": ""}):
            catalog.search(channel, "track", {"query": "Clouds"})
            channel.send.assert_called_with(("error", "spotify_not_configured"))
        with TemporaryDirectory() as tmp, patch.object(auth.Path, "home", return_value=auth.Path(tmp)), \
                patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": "app"}), \
                patch.object(auth.SpotifyPKCE, "get_authorization_code") as prompt:
            catalog.search(channel, "track", {"query": "Clouds"})
            prompt.assert_not_called()
            channel.send.assert_called_with(("error", "spotify_login_required"))

    def test_pkce_login_and_automatic_refresh_share_the_same_cache(self):
        with TemporaryDirectory() as tmp, patch.object(auth.Path, "home", return_value=auth.Path(tmp)), \
                patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": "app"}), \
                patch.object(auth.SpotifyPKCE, "get_authorization_code", return_value="code"), \
                patch("requests.Session.post") as post, patch("builtins.print"):
            post.return_value.json.return_value = {
                "scope": auth.SCOPES, "expires_in": 0, "access_token": "old", "refresh_token": "refresh",
            }
            auth.login()
            fields = post.call_args.kwargs["data"]
            self.assertEqual(fields["grant_type"], "authorization_code")
            self.assertEqual(fields["redirect_uri"], auth.REDIRECT)
            self.assertIn("code_verifier", fields)
            self.assertNotIn("client_secret", fields)
            post.return_value.json.return_value = {
                "scope": auth.SCOPES, "expires_in": 3600, "access_token": "new",
            }
            self.assertEqual(auth.CachedAuth().get_access_token(), "new")
            self.assertEqual(post.call_args.kwargs["data"]["refresh_token"], "refresh")
            self.assertEqual(auth.CachedAuth().get_access_token(), "new")
            self.assertEqual(post.call_count, 2)

    def test_provider_errors_are_sanitized(self):
        for code, reason in [(401, "spotify_login_required"), (403, "spotify_forbidden"),
                             (404, "spotify_unavailable"), (429, "spotify_rate_limited")]:
            channel = MagicMock()
            with patch.object(catalog, "client", side_effect=SpotifyException(code, -1, "token")):
                catalog.search(channel, "track", {"query": "Clouds"})
            channel.send.assert_called_with(("error", reason))

    def test_websocket_session_pause_resume_and_stop(self):
        commands = []
        snapshot = state("old", status="paused", active=False)
        auth_state = {"type": "auth_state", "logged_in": True}

        def receiver(socket):
            socket.send(json.dumps(auth_state))
            socket.send(json.dumps(snapshot))
            for raw in socket:
                data = json.loads(raw)
                op = data["command"]
                if op == "get_auth_state":
                    socket.send(json.dumps(auth_state))
                elif op == "get_state":
                    socket.send(json.dumps(snapshot))
                else:
                    commands.append(data)
                    if op == "activate":
                        snapshot["is_active"] = True
                    if op == "play":
                        snapshot["status"] = "playing"
                        if "uri" in data:
                            snapshot["item"]["uri"] = data["uri"]
                    if op == "pause":
                        snapshot["status"] = "paused"
                    socket.send(json.dumps({"type": "command_result", "command": op}))

        with serve(receiver, "127.0.0.1", 0) as server, TemporaryDirectory() as tmp, \
                patch.dict(os.environ, {"SOLOIST_DATA_DIR": tmp}):
            Path(tmp, "ws.addr").write_text("127.0.0.1")
            Path(tmp, "ws.port").write_text(str(server.socket.getsockname()[1]))
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            worker = Worker(soloist.play, TRACK, {"shuffle": False, "repeat": "off", "volume": 37})
            try:
                self.assertIsNone(worker.read(10))
                self.assertTrue(worker.started)
                self.assertEqual(worker.read(10), ("playing", None))
                worker.pause()
                self.assertEqual(snapshot["status"], "paused")
                worker.resume()
                self.assertEqual(worker.read(5), ("playing", None))
            finally:
                worker.close()
        self.assertEqual(snapshot["status"], "paused")
        self.assertEqual([x.get("uri") for x in commands if x["command"] == "play"], ["spotify:track:abc", None])
        self.assertIn({"type": "command", "command": "set_volume", "volume": 37}, commands)

    def test_worker_closes_socket_before_reporting_completion(self):
        channel = MagicMock()
        channel.recv.side_effect = ["start", "stop"]
        channel.poll.return_value = True
        with patch.object(soloist, "connection") as connect, patch.object(soloist, "Soloist"):
            connect.return_value.__exit__.side_effect = lambda *_: channel.send.assert_called_once_with(
                ("request_start", None)
            )
            soloist.play(channel, TRACK, {})
        connect.return_value.__exit__.assert_called_once()
        self.assertEqual(channel.send.call_args, call(("end", None)))

    def test_lost_play_or_resume_reply_still_pauses_matching_audio(self):
        for resume in (False, True):
            with self.subTest(resume=resume), patch.object(soloist, "connection"), \
                    patch.object(soloist, "Soloist") as receiver:
                channel, device = MagicMock(), receiver.return_value
                channel.recv.side_effect = ["start", "pause", "resume"]
                channel.poll.side_effect = [False, False, True]
                snapshot = state(status="paused")
                device.state.return_value = snapshot

                def dispatch(command, snapshot=snapshot, resume=resume, **fields):
                    if command == "play":
                        snapshot["status"] = "playing"
                        if not resume or "uri" not in fields:
                            raise auth.SpotifyError("soloist_timeout")
                    elif command == "pause":
                        snapshot["status"] = "paused"

                device.command.side_effect = dispatch
                soloist.play(channel, TRACK, {"repeat": "off", "shuffle": False})
                self.assertEqual(snapshot["status"], "paused")
                self.assertEqual(device.command.call_args_list.count(call("pause")), 2 if resume else 1)
                self.assertEqual(channel.send.call_args, call(("error", "soloist_timeout")))

    def test_lost_play_reply_with_unreachable_receiver_is_unsafe(self):
        channel = MagicMock()
        channel.recv.return_value = "start"
        channel.poll.return_value = False
        with patch.object(soloist, "connection") as connect, patch.object(soloist, "Soloist") as receiver:
            connect.return_value.__exit__.side_effect = OSError("socket closed")
            device = receiver.return_value
            device.state.side_effect = [state("old"), auth.SpotifyError("soloist_offline")]
            device.command.side_effect = auth.SpotifyError("soloist_timeout")
            soloist.play(channel, TRACK, {})
        self.assertEqual(channel.send.call_args, call(("unsafe", None)))

    def test_no_playback_before_controller_grant(self):
        channel = MagicMock()
        channel.recv.return_value = "stop"
        with patch.object(soloist, "connection"), patch.object(soloist, "Soloist") as receiver:
            soloist.play(channel, TRACK, {})
        channel.send.assert_called_once_with(("request_start", None))
        receiver.return_value.command.assert_not_called()

    def test_album_continues_across_tracks_and_ends_when_replaced(self):
        channel, device = MagicMock(), MagicMock()
        context = "spotify:album:abc"
        device.state.side_effect = [state("old"), state(context=context), state("two", context=context), state("other")]
        channel.poll.return_value = False
        player = soloist.Player(device, [context], {"shuffle": True, "repeat": "context"})
        player.run(channel)
        self.assertEqual(channel.send.call_count, 2)
        device.command.assert_any_call("play", uri=context)
        device.command.assert_any_call("set_shuffle", enabled=True)
        device.command.assert_any_call("set_repeat_context", enabled=True)
        self.assertFalse(player.active)

    def test_transfer_or_skip_leaves_other_playback_alone(self):
        for new in (state("other"), state(active=False), state(status="paused")):
            device = MagicMock()
            player = soloist.Player(device, ["spotify:track:abc"], {})
            player.active = player.confirmed = True
            device.state.return_value = new
            self.assertFalse(player.pause())
            device.command.assert_not_called()

    def test_only_one_upcoming_song_is_added_at_a_time(self):
        device = MagicMock()
        player = soloist.Player(device, ["spotify:track:abc", "spotify:track:def"], {"repeat": "off"})
        player.advance(state())
        player.advance(state())
        player.advance(state("def"))
        device.command.assert_called_once_with("add_to_queue", uri="spotify:track:def")

    def test_stop_before_start_never_calls_soloist(self):
        for commands in (["stop"], ["pause", "stop"]):
            channel, device = MagicMock(), MagicMock()
            channel.poll.return_value = True
            channel.recv.side_effect = commands
            soloist.Player(device, ["spotify:track:abc"], {}).run(channel)
            device.command.assert_not_called()

    def test_worker_control_round_trip(self):
        worker = Worker(controlled)
        try:
            self.assertIsNone(worker.read(10))
            self.assertTrue(worker.started)
            self.assertEqual(worker.read(10), ("playing", None))
            worker.pause()
            worker.resume()
            self.assertEqual(worker.read(5), ("playing", None))
        finally:
            worker.close()
        self.assertEqual(worker.terminal, ("end", None))

    def test_stop_with_unread_start_request_does_not_grant_playback(self):
        worker = Worker(controlled)
        try:
            self.assertTrue(worker.channel.poll(10))
            worker.pause()
            worker.resume()
        finally:
            worker.close()
        self.assertFalse(worker.started)
        self.assertIsNone(worker.terminal)

    def test_stop_interrupts_blocked_worker(self):
        worker = Worker(blocked)
        try:
            self.assertEqual(worker.read(10), ("fetching", None))
        finally:
            start = monotonic()
            worker.close()
        self.assertLess(monotonic() - start, 3)
        with self.assertRaises(ValueError):
            worker.process.is_alive()


@unittest.skipUnless(find_spec("robot_lamp_sdk"), "Requires the lamp adapter")
class MusicTests(LaptopTestCase):
    def setUp(self):
        super().setUp()
        self.speaker = self.robot.speaker
        self.rt.tick()

    def sample(self, seconds, *boxes, face=False):
        self.now += seconds
        self.face.output = FaceScene(self.now, ((.5, .5, 1.5),))
        if face:
            self.face.alerts.append(self.now)
        self.objects.tracks.update(self.now, 1.5, boxes)
        self.rt.tick()
        self.assertFalse(self.rt.fault, self.rt.fault)

    def play(self, **options):
        self.selection = music_selection(self, self.rt)
        run = self.rt.start("play_music", {**self.selection, **options})
        self.assertEqual(run["status"], "RUNNING", run)
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        self.source = self.rt.by_name("play_music").handler.worker
        self.source.read.return_value = None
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
        self.speaker.stream.assert_called_once()
        self.source.close.assert_not_called()
        self.source.read.return_value = ("end", None)
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["status"], "SUCCESS")
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.assertFalse(self.rt.resources.loans)
        self.assertFalse(self.rt.get(key)["resources"]["held"])
        self.assertFalse(self.rt.get(self.voice.id)["resources"]["lent_to"])
        self.source.close.assert_called_once()
        self.sample(.1)
        self.assertEqual(self.speaker.stream.call_count, 2)

    def test_dance_borrows_music_then_music_returns_to_voice(self):
        key = self.play()
        dance = self.rt.start("dance_gangnam")
        self.assertEqual(dance["status"], "RUNNING", dance)
        self.assertEqual(self.rt.get(key)["phase"], "SUSPENDED")
        music = self.rt.by_name("play_music").handler.ctx
        self.assertEqual(music.lent_resources, {"audio.output"})
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        self.source.pause.assert_called_once()
        self.rt.cancel(dance["run_id"])
        self.assertFalse(music.lent_resources)
        self.source.resume.assert_called_once()
        self.source.read.return_value = ("playing", None)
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
        self.source.close.assert_called_once()
        self.assertFalse(self.rt.resources.loans)
        self.assertIsNone(self.robot.state()["motion"])

    def test_optional_failure_suppressed_until_end(self):
        with patch.object(self.robot.capabilities["sway"], "start", side_effect=ValueError("busy")) as start:
            key = self.play()
            self.sample(.1)
            self.sample(.1)
            start.assert_called_once()
        self.assertIn("sway", self.rt.get(key)["resources"]["optional_errors"])
        self.source.close.assert_not_called()

    def test_unconfirmed_stop_never_returns_speaker(self):
        key = self.play(sway=False)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        self.source.close.side_effect = RuntimeError("stuck speaker")
        self.rt.cancel(key)
        self.rt.tick()
        self.assertTrue(self.rt.fault)
        self.speaker.stream.assert_called_once()

    def test_rest_stops_music(self):
        key = self.play()
        self.rt.start("rest", {"duration_s": 2})
        self.rt.tick()
        self.assertEqual(self.rt.get(key)["status"], "CANCELLED")
        self.assertFalse(self.rt.resources.loans)
        self.source.close.assert_called_once()

    def test_shutdown_stops_music(self):
        self.play()
        self.rt.close()
        self.source.close.assert_called_once()
        self.assertFalse(self.rt.resources.loans)
        self.assertFalse(any(self.rt.resources.snapshot().values()))

    def test_unknown_selection_leaves_voice_alone(self):
        bad = self.rt.start("play_music", {"source": "selection", "search_id": "bad", "item_id": "abc"})
        self.assertEqual(bad["reason"], "result_unavailable")
        self.assertFalse(self.voice.handler.ctx.lent_resources)

    def test_selection_requires_the_correct_producer_and_track(self):
        other = self.rt.start("list_reminders", {})
        self.assertEqual(other["status"], "SUCCESS")
        wrong = self.rt.start("play_music", {"source": "selection", "search_id": other["run_id"], "item_id": "abc"})
        self.assertEqual(wrong["reason"], "result_unavailable")
        selection = music_selection(self, self.rt)
        mismatch = self.rt.start("play_music", {**selection, "item_id": "xyz"})
        self.assertEqual(mismatch["reason"], "invalid_selection")
        self.rt.history.pop(selection["search_id"])
        self.assertEqual(self.rt.start("play_music", selection)["reason"], "result_unavailable")
        self.assertFalse(self.voice.handler.ctx.lent_resources)

    def test_cancel_during_collection_lookup_releases_speaker_without_fault(self):
        with patch.object(provider, "play", blocked):
            run = self.rt.start("play_music", {"source": "liked"})
            self.assertEqual(run["status"], "RUNNING", run)
            worker = self.rt.by_name("play_music").handler.worker
            self.assertEqual(worker.read(10), ("fetching", None))
            start = monotonic()
            self.rt.cancel(run["run_id"])
            self.sample(0)
            self.assertLess(monotonic() - start, 3)
            self.assertEqual(self.rt.get(run["run_id"])["status"], "CANCELLED")
            self.assertFalse(self.voice.handler.ctx.lent_resources)

    @patch(MUSIC_WORKER)
    def test_collection_needs_no_search_and_validates_options(self, worker):
        worker.return_value.read.return_value = None
        for args in ({"source": "liked", "time_range": "short_term"},
                     {"source": "top_tracks", "item_id": "xyz"},
                     {"source": "recently_played", "limit": 51},
                     {"source": "liked", "volume": -1},
                     {"search_id": "old", "track_id": "xyz"}):
            self.assertEqual(self.rt.start("play_music", args)["category"], "VALIDATION_FAILURE")
        worker.assert_not_called()
        args = {"source": "top_tracks", "limit": 15, "time_range": "short_term", "shuffle": True}
        song = self.rt.start("play_music", args)
        self.assertEqual(song["status"], "RUNNING", song)
        self.assertEqual(worker.call_args.args[1:], (None, dict(args, repeat="off")))
        self.rt.cancel(song["run_id"])

    def test_playback_requires_both_selection_ids(self):
        for args in ({}, {"item_id": "abc"}, {"source": "selection", "search_id": "search"}, {"demo": True}):
            with self.subTest(args=args):
                self.assertEqual(self.rt.start("play_music", args)["category"], "VALIDATION_FAILURE")
        self.assertFalse(self.voice.handler.ctx.lent_resources)

    @patch(MUSIC_WORKER)
    def test_pending_stop_timeout_and_error_release_loan(self, worker):
        args = music_selection(self, self.rt, worker)
        for reason in ("cancelled", "music_stalled", "soloist_unpaired", "spotify_forbidden"):
            with self.subTest(reason=reason):
                worker.return_value = source = MagicMock()
                source.read.return_value = None
                key = self.rt.start("play_music", args)["run_id"]
                self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
                self.assertFalse(self.rt.get(key)["resources"]["optional_held"])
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
                self.sample(.1)
