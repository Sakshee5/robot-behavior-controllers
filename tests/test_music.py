"""Exercise music search and Spotify playback with no devices, network calls or API keys."""

import json
import os
import unittest
from concurrent.futures import Future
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
from behavior_controllers.behaviors.helpers.music import spotify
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


def pause_worker(worker):
    deadline = monotonic() + 5
    while not worker.pause():
        if monotonic() >= deadline:
            raise AssertionError("No pause acknowledgement")
        sleep(.01)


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
                    if op == "set_volume":
                        if data["volume"] == 13:
                            socket.send(json.dumps({"type": "error", "message": "rejected"}))
                            continue
                        snapshot["volume"] = data["volume"]
                    if op == "play":
                        snapshot["status"] = "playing"
                        if "uri" in data:
                            snapshot["item"]["uri"] = data["uri"]
                    if op == "pause":
                        snapshot["status"] = "paused"
                    if op == "seek":
                        snapshot["position"] = {"position_ms": data["position_ms"]}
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

                def control(action, **fields):
                    request = worker.control({"action": action, **fields})
                    deadline = monotonic() + 5
                    while not request.done() and monotonic() < deadline:
                        worker.read(.2)
                    return request.result(timeout=0)

                snapshot["volume"] = 41  # An external adjustment supersedes the startup setting.
                for change, expected in [({"delta": 10}, 51), ({"delta": -5}, 46), ({"volume": 88}, 88),
                                         ({"delta": 20}, 100), ({"delta": -100}, 0)]:
                    self.assertEqual(control("volume", **change), {"action": "volume", "volume": expected})
                    self.assertEqual(snapshot["volume"], expected)
                    self.assertEqual(snapshot["status"], "playing")
                with self.assertRaises(BehaviorFailure) as rejected:
                    control("volume", volume=13)
                self.assertEqual(rejected.exception.reason, "soloist_rejected")
                self.assertEqual([x["command"] for x in commands if x["command"] in ("play", "pause")], ["play"])
                self.assertEqual(control("seek", position_s=90)["position_s"], 90)
                self.assertEqual(snapshot["position"]["position_ms"], 90000)
                self.assertEqual(control("pause"), {"action": "pause"})
                self.assertEqual(snapshot["status"], "paused")
                self.assertEqual(control("volume", delta=5)["volume"], 5)
                pause_worker(worker)  # A dance while explicitly paused must leave the song paused.
                worker.resume()
                self.assertEqual(worker.read(5), ("user_paused", None))
                self.assertEqual(snapshot["status"], "paused")
                self.assertEqual(control("resume"), {"action": "resume"})
                self.assertEqual(snapshot["position"]["position_ms"], 90000)
                self.assertEqual(control("restart")["position_s"], 0)
                self.assertEqual(snapshot["position"]["position_ms"], 0)
                with self.assertRaises(BehaviorFailure) as unavailable:
                    control("next")
                self.assertEqual(unavailable.exception.reason, "track_unavailable")
                pending = worker.control({"action": "volume", "volume": 42})
                pause_worker(worker)
                self.assertEqual(pending.result(timeout=0), {"action": "volume", "volume": 42})
                self.assertEqual(snapshot["status"], "paused")
                worker.resume()
                self.assertEqual(worker.read(5), ("playing", None))
            finally:
                worker.close().result(timeout=8)
        self.assertEqual(snapshot["status"], "paused")
        self.assertEqual([x.get("uri") for x in commands if x["command"] == "play"], ["spotify:track:abc", None, None])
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

    def test_context_navigation_confirms_track_changes_and_checks_availability(self):
        device = MagicMock()
        context = "spotify:playlist:abc"
        player = soloist.Player(device, [context], {})
        first = state("a", context=context)
        second = dict(state("b", context=context), position={"position_ms": 9000})
        device.state.side_effect = [first, second, second, first, dict(first, available_actions={})]
        for action in ("next", "previous"):
            self.assertEqual(player.control({"action": action}), {"action": action})
        with self.assertRaisesRegex(auth.SpotifyError, "track_unavailable"):
            player.control({"action": "previous"})
        self.assertEqual(device.command.call_args_list, [
            call("skip_next"), call("seek", position_ms=0), call("skip_prev"),
        ])

    def test_collection_navigation_stays_in_order_and_respects_repeat(self):
        device = MagicMock()
        a, b = "spotify:track:a", "spotify:track:b"
        player = soloist.Player(device, [a, b], {"repeat": "off"})
        player.confirmed = True
        player.advance(state("a"))
        device.state.side_effect = [state("a"), state("a"), state("b"), state("b"), state("b"), state("a")]
        with self.assertRaisesRegex(auth.SpotifyError, "track_unavailable"):
            player.control({"action": "previous"})
        player.control({"action": "next"})
        self.assertEqual(player.playback_status(state("b")), "playing")
        self.assertEqual(player.current, b)
        with self.assertRaisesRegex(auth.SpotifyError, "track_unavailable"):
            player.control({"action": "next"})
        player.control({"action": "previous"})
        self.assertEqual(player.playback_status(state("a")), "playing")
        self.assertEqual((player.current, player.upcoming), (a, b))
        self.assertEqual(device.command.call_args_list, [
            call("add_to_queue", uri=b), call("skip_next"), call("play", uri=a), call("add_to_queue", uri=b),
        ])
        player.options["repeat"] = "context"
        device.state.side_effect = [state("a"), state("b")]
        player.control({"action": "previous"})
        player.playback_status(state("b"))
        self.assertEqual((player.current, player.upcoming), (b, a))

    def test_resume_with_lost_acknowledgement_uses_confirmed_receiver_state(self):
        device = MagicMock()
        player = soloist.Player(device, ["spotify:track:abc"], {})
        player.confirmed = True
        paused = state(status="paused")
        device.state.side_effect = [state(), paused, paused, state()]
        device.command.side_effect = auth.SpotifyError("soloist_timeout")
        player.control({"action": "pause"})
        self.assertEqual(player.playback_status(paused), "user_paused")
        self.assertIsNone(player.playback_status(state()))  # External play cannot reclaim a loan.
        self.assertEqual(player.control({"action": "resume"}), {"action": "resume"})
        self.assertEqual(player.playback_status(state()), "playing")

    def test_late_user_resume_must_stop_before_release(self):
        channel = MagicMock()
        channel.poll.side_effect = [False, False, True, True]
        channel.recv.side_effect = ["start", {"action": "pause"}, {"action": "resume"}]
        paused = state(status="paused")
        with patch.object(soloist, "connection"), patch.object(soloist, "Soloist") as receiver, \
                patch.object(soloist, "monotonic", side_effect=[0, 0, 0, 2, 2, 2]), patch.object(soloist, "sleep"):
            device = receiver.return_value
            device.state.side_effect = [
                state("old"), state(), state(), paused, paused,  # play, then pause
                paused, paused, state(), paused,  # resume times out, then starts during cleanup
            ]
            soloist.play(channel, TRACK, {"repeat": "off"})
        channel.send.assert_any_call(("control_error", "soloist_timeout"))
        self.assertEqual(device.command.call_args_list[-2:], [call("play"), call("pause")])
        self.assertEqual(channel.send.call_args, call(("end", None)))

    def test_user_pause_never_resumes_an_external_selection(self):
        device = MagicMock()
        context = "spotify:album:abc"
        player = soloist.Player(device, [context], {})
        paused = state(status="paused", context=context)
        replacement = state("different", status="paused", context=context)
        device.state.side_effect = [state(context=context), paused, paused, replacement]
        player.control({"action": "pause"})
        with self.assertRaisesRegex(auth.SpotifyError, "music_paused"):
            player.control({"action": "next"})
        with self.assertRaisesRegex(auth.SpotifyError, "music_not_playing"):
            player.control({"action": "resume"})
        self.assertIsNone(player.playback_status(replacement))
        device.command.assert_called_once_with("pause")

    def test_transfer_or_skip_leaves_other_playback_alone(self):
        for new in (state("other"), state(active=False), state(status="paused")):
            device = MagicMock()
            player = soloist.Player(device, ["spotify:track:abc"], {})
            player.active = player.confirmed = True
            device.state.return_value = new
            with self.assertRaisesRegex(auth.SpotifyError, "music_not_playing"):
                player.control({"action": "volume", "volume": 65})
            self.assertFalse(player.pause())
            device.command.assert_not_called()

    def test_relative_volume_requires_a_valid_receiver_level(self):
        device = MagicMock()
        player = soloist.Player(device, ["spotify:track:abc"], {})
        for invalid in (None, True, "50", -1, 101):
            device.state.return_value = dict(state(), volume=invalid)
            with self.assertRaisesRegex(auth.SpotifyError, "volume_unavailable"):
                player.control({"action": "volume", "delta": 10})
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
            pause_worker(worker)
            worker.resume()
            self.assertEqual(worker.read(5), ("playing", None))
        finally:
            worker.close().result(timeout=8)
        self.assertEqual(worker.terminal, ("end", None))

    def test_cancelled_pause_cannot_acknowledge_a_second_loan_after_resuming(self):
        worker = Worker.__new__(Worker)
        worker.started, worker.terminal, worker.loan = True, None, None
        worker.channel = MagicMock()
        worker.channel.poll.side_effect = [False, True]
        worker.channel.recv.return_value = ("paused", None)
        self.assertFalse(worker.pause())
        worker.resume()
        self.assertTrue(worker.pause())
        worker.channel.send.assert_called_once_with("pause")
        worker.resume()
        self.assertEqual(worker.channel.send.call_args_list, [call("pause"), call("resume")])

    def test_stop_with_unread_start_request_does_not_grant_playback(self):
        worker = Worker(controlled)
        try:
            self.assertTrue(worker.channel.poll(10))
            pause_worker(worker)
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
            self.face.ctx.emit("face_alert", observed_at=self.now)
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

    def test_frozen_position_is_not_progress(self):
        key = self.play(sway=False)
        player = soloist.Player(MagicMock(), ["spotify:track:abc"], {"repeat": "off"})
        snapshot = dict(state(), position={"position_ms": 123, "speed": 1})
        for i in range(16):
            snapshot["position"]["timestamp_ms"] = i * 1000
            self.source.read.return_value = (player.playback_status(snapshot), None)
            self.sample(1)
        self.assertEqual(self.rt.get(key)["reason"], "music_stalled")

    def test_control_requires_exact_action_arguments_and_a_session(self):
        for args in ({}, {"volume": 10, "delta": -2}, {"delta": 101}, {"delta": -101},
                     {"volume": -1}, {"volume": 101}, {"delta": 0.5}, {"position_s": 5}):
            self.assertEqual(self.rt.start("control_music", {"action": "volume", **args})["category"],
                             "VALIDATION_FAILURE")
        for args in ({}, {"volume": 5}, {"action": "status"}, {"action": "skip"}, {"action": "stop"},
                     {"action": "pause", "delta": -2}, {"action": "resume", "volume": 60},
                     {"action": "seek"}, {"action": "seek", "position_s": -1}, {"action": "seek", "delta": 5}):
            self.assertEqual(self.rt.start("control_music", args)["category"], "VALIDATION_FAILURE")
        missing = self.rt.start("control_music", {"action": "resume"})
        self.assertEqual(missing["reason"], "music_not_playing")
        self.assertEqual(missing["category"], "PRECONDITION_FAILURE")
        self.assertEqual(missing["failure_phase"], "VALIDATING")
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.play()
        self.rt.start("dance_gangnam")
        self.assertEqual(self.rt.start("control_music", {"action": "pause"})["reason"], "music_not_playing")
        self.source.control.assert_not_called()

    def test_queued_control_rechecks_the_original_session(self):
        key = self.play()
        pending = Future()
        self.source.control.return_value = pending
        self.rt.start("control_music", {"action": "volume", "delta": 10})
        queued = self.rt.start("control_music", {"action": "pause"})
        self.assertEqual(queued["phase"], "ACQUIRING")
        original = self.source
        self.rt.cancel(key)
        replacement = self.play()
        pending.set_exception(BehaviorFailure("music_not_playing"))
        self.sample(.1)
        failure = self.rt.get(queued["run_id"])
        self.assertEqual(failure["category"], "PRECONDITION_FAILURE")
        self.assertEqual(failure["failure_phase"], "PREPARING")
        self.assertEqual(failure["reason"], "music_not_playing")
        original.control.assert_called_once()
        self.source.control.assert_not_called()
        self.assertEqual(self.rt.get(replacement)["status"], "RUNNING")

    def test_control_requests_preserve_song_sway_and_speaker_loan(self):
        key = self.play()
        before = self.rt.get(key)["resources"]
        up, down = Future(), Future()
        self.source.control.side_effect = [up, down]
        first = self.rt.start("control_music", {"action": "volume", "delta": 10})
        second = self.rt.start("control_music", {"action": "volume", "delta": -5})
        self.assertEqual(first["status"], "RUNNING")
        self.assertEqual(second["phase"], "ACQUIRING")
        self.source.control.assert_called_once_with({"action": "volume", "delta": 10})
        up.set_result({"action": "volume", "volume": 60})
        self.sample(.1)
        self.assertEqual(self.rt.get(first["run_id"])["result"], {"action": "volume", "volume": 60})
        self.source.control.assert_called_with({"action": "volume", "delta": -5})
        down.set_exception(BehaviorFailure("soloist_rejected"))
        self.sample(.1)
        self.assertEqual(self.rt.get(second["run_id"])["reason"], "soloist_rejected")
        self.assertEqual(self.rt.get(key)["status"], "RUNNING")
        self.assertEqual(self.rt.get(key)["resources"], before)
        self.source.pause.assert_not_called()
        self.source.close.assert_not_called()

    def pause_music(self):
        key = self.play()
        reply = Future()
        self.source.control.return_value = reply
        command = self.rt.start("control_music", {"action": "pause"})
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        self.source.read.return_value = ("control_result", {"action": "pause"})
        reply.set_result({"action": "pause"})
        self.sample(.1)
        self.source.read.return_value = None
        self.assertEqual(self.rt.get(command["run_id"])["status"], "SUCCESS")
        self.assertEqual(self.rt.get(key)["resources"]["held"], {})
        self.assertEqual(self.rt.get(key)["phase"], "SUSPENDED")
        self.assertEqual(self.rt.get(key)["suspension_reason"], "voluntary")
        self.assertEqual(self.rt.get(key)["resources"]["borrowed_from"], {})
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.assertEqual(self.voice.phase, "RUNNING")
        return key

    def test_automatic_resume_cannot_borrow_with_the_original_request(self):
        key = self.pause_music()
        ticket = self.voice.handler.ctx.request("control_music", {"action": "resume"}, "automatic")
        self.sample(.1)
        self.assertEqual(ticket.receipt()["reason"], "resume_requires_request")
        self.assertEqual(self.rt.get(key)["suspension_reason"], "voluntary")
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.source.control.assert_called_once_with({"action": "pause"})

    def test_pause_allows_speech_and_resume_acquires_before_play(self):
        key = self.pause_music()
        self.voice.handler.audio.play(bytes(960))
        self.sample(45)
        self.assertEqual(self.speaker.stream.call_count, 2)
        self.speaker.stream.return_value.append.assert_called_once()
        self.assertEqual(self.rt.get(key)["status"], "RUNNING")
        self.assertFalse(self.rt.get(key)["resources"]["optional_held"])
        reply = Future()

        def resume(options):
            self.assertEqual(self.rt.get(key)["phase"], "RUNNING")
            self.assertNotIn("suspension_reason", self.rt.get(key))
            self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
            self.assertFalse(self.voice.handler.audio.enabled)
            self.assertIsNone(self.voice.handler.operation)
            return reply

        self.source.control.side_effect = resume
        command = self.rt.start("control_music", {"action": "resume"})
        self.assertEqual(command["status"], "RUNNING")
        self.source.read.return_value = ("user_paused", None)  # Queued before the resume command.
        self.sample(.1)
        self.assertEqual(self.voice.handler.ctx.lent_resources, {"audio.output"})
        self.source.read.return_value = ("control_result", {"action": "resume"})
        reply.set_result({"action": "resume"})
        self.sample(.1)
        self.assertEqual(self.rt.get(command["run_id"])["status"], "SUCCESS")
        self.assertEqual(self.rt.get(key)["resources"]["borrowed_from"]["audio.output"]["run_id"], self.voice.id)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])
        self.source.close.assert_not_called()

    def test_paused_music_does_not_take_speaker_from_dance(self):
        key = self.pause_music()
        dance = self.rt.start("dance_gangnam")
        self.assertEqual(dance["resources"]["borrowed_from"]["audio.output"]["run_id"], self.voice.id)
        busy = self.rt.start("control_music", {"action": "resume"})
        self.assertEqual(busy["reason"], "resource_busy")
        self.assertEqual(busy["category"], "RESOURCE_FAILURE")
        self.assertEqual(self.rt.get(key)["suspension_reason"], "voluntary")
        self.source.control.assert_called_once_with({"action": "pause"})
        self.rt.cancel(dance["run_id"])
        self.source.resume.assert_not_called()
        self.assertEqual(self.rt.get(key)["suspension_reason"], "voluntary")
        self.assertFalse(self.voice.handler.ctx.lent_resources)
        self.assertEqual(self.rt.get(key)["status"], "RUNNING")
        self.rt.cancel(key)
        self.source.close.assert_called_once()
        self.assertTrue(self.voice.handler.audio.enabled)

    def test_rejected_resume_returns_audio_after_pause_confirmation(self):
        self.pause_music()
        reply = Future()
        self.source.control.return_value = reply
        command = self.rt.start("control_music", {"action": "resume"})
        self.source.read.return_value = ("control_error", "soloist_rejected")
        reply.set_exception(BehaviorFailure("soloist_rejected"))
        self.sample(.1)
        self.assertEqual(self.rt.get(command["run_id"])["reason"], "soloist_rejected")
        self.assertFalse(self.voice.handler.audio.enabled)
        self.source.read.return_value = ("user_paused", None)
        self.sample(.1)
        self.assertTrue(self.voice.handler.audio.enabled)
        self.source.control.side_effect = BehaviorFailure("music_worker_stopped")
        failure = self.rt.start("control_music", {"action": "resume"})
        self.assertEqual(failure["reason"], "music_worker_stopped")
        self.assertTrue(self.voice.handler.audio.enabled)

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

    def test_pending_pause_holds_speaker_and_allows_other_actions(self):
        key = self.play()
        self.source.pause.return_value = False
        dance = self.rt.start("dance_gangnam")
        self.assertEqual(dance["phase"], "ACQUIRING")
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {key: "write"})
        light = self.rt.start("set_light", {"brightness": .42})
        self.assertNotEqual(light["status"], "FAILED")
        self.assertEqual(self.rt.get(key)["phase"], "RUNNING")
        self.source.pause.return_value = True
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["suspension_reason"], "loan")
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {dance["run_id"]: "write"})
        self.rt.cancel(dance["run_id"])
        self.source.resume.assert_called_once()

    def test_user_pause_during_pending_speaker_loan_is_rejected(self):
        key = self.play()
        self.source.pause.return_value = False
        dance = self.rt.start("dance_gangnam")
        self.assertEqual(dance["phase"], "ACQUIRING")
        song = self.rt.by_name("play_music")
        self.assertTrue(self.rt.resources.is_preparing_loan(song))

        pause = self.rt.start("control_music", {"action": "pause"})
        self.assertEqual(pause["reason"], "music_not_playing")
        self.source.control.assert_not_called()
        # The lifecycle guard also protects callers that bypass music controls.
        with self.assertRaisesRegex(BehaviorFailure, "invalid_suspension"):
            song.handler.ctx.suspend()
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {key: "write"})

        self.source.pause.return_value = True
        self.sample(.1)
        self.assertFalse(self.rt.resources.is_preparing_loan(song))
        self.assertEqual(self.rt.get(key)["suspension_reason"], "loan")
        self.rt.cancel(dance["run_id"])
        self.source.resume.assert_called_once()
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {key: "write"})

    def test_user_pause_confirmed_during_pending_loan_survives_dance(self):
        key = self.play()
        reply = Future()
        self.source.control.return_value = reply
        pause = self.rt.start("control_music", {"action": "pause"})
        self.source.pause.return_value = False
        dance = self.rt.start("dance_gangnam")
        self.assertEqual(dance["phase"], "ACQUIRING")

        # The worker can acknowledge the user command before the loan pause.
        reply.set_result({"action": "pause"})
        self.sample(.1)
        self.assertEqual(self.rt.get(pause["run_id"])["status"], "SUCCESS")
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {key: "write"})
        self.source.pause.return_value = True
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["suspension_reason"], "loan")

        self.rt.cancel(dance["run_id"])
        self.source.read.return_value = ("user_paused", None)
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["suspension_reason"], "voluntary")
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {self.voice.id: "write"})
        self.source.control.assert_called_once_with({"action": "pause"})

    def test_cancel_waiting_dance_rolls_back_pending_pause(self):
        key = self.play()
        self.source.pause.return_value = False
        dance = self.rt.start("dance_gangnam")
        self.rt.cancel(dance["run_id"])
        self.source.resume.assert_called_once()
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {key: "write"})
        self.source.read.return_value = ("playing", None)
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], ["sway"])

    def test_loan_timeout_rolls_back_without_granting_the_speaker(self):
        key = self.play()
        self.source.pause.return_value = False
        dance = self.rt.start("dance_gangnam")
        self.sample(5)
        self.assertEqual(self.rt.get(dance["run_id"])["reason"], "acquisition_timeout")
        self.source.resume.assert_called_once()
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {key: "write"})
        self.assertFalse(self.rt.resources.is_preparing_loan(self.rt.by_name("play_music")))

    def test_cancel_holds_speaker_until_worker_confirms_stop(self):
        key = self.play()
        stopped = Future()
        self.source.close.return_value = stopped
        closing = self.rt.cancel(key)
        try:
            self.assertEqual(closing["phase"], "FINALIZING")
            self.sample(.1)
            self.assertEqual(self.rt.resources.snapshot()["audio.output"], {key: "write"})
            self.assertFalse(self.voice.handler.audio.enabled)
        finally:
            stopped.set_result(None)
        self.sample(.1)
        self.assertEqual(self.rt.get(key)["status"], "CANCELLED")
        self.assertTrue(self.voice.handler.audio.enabled)
        self.source.close.assert_called_once()

    def test_dance_borrows_music_then_music_returns_to_voice(self):
        key = self.play()
        dance = self.rt.start("dance_gangnam")
        self.assertEqual(dance["status"], "RUNNING", dance)
        self.assertEqual(self.rt.get(key)["phase"], "SUSPENDED")
        self.assertEqual(self.rt.get(key)["suspension_reason"], "loan")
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
            self.source.read.return_value = ("buffering", None)
            self.sample(.1)
            self.source.read.return_value = ("playing", None)
            self.sample(.1)
            start.assert_called_once()
        self.assertIn("sway", self.rt.get(key)["resources"]["optional_errors"])
        self.source.close.assert_not_called()

    def test_unconfirmed_stop_never_returns_speaker(self):
        key = self.play(sway=False)
        self.assertEqual(self.rt.get(key)["resources"]["optional_held"], [])
        stopped = Future()
        self.source.close.return_value = stopped
        self.rt.cancel(key)
        stopped.set_exception(RuntimeError("stuck speaker"))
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
        with patch.object(spotify, "play", blocked):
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
