"""Exercise the real profile and voice tools. All devices, time and storage are private to each test."""

import json
import unittest
from concurrent.futures import Future
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np
from behavior_adapter import load_manifest
from behavior_controllers.deployment import plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime

PROFILE = Path(__file__).resolve().parents[1] / "profiles/turtlebot3/companion.yaml"


class PlacesTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        deployment = profile(PROFILE)
        self.pose = {**deployment.settings["named_places"]["home"], "frame": "map",
                     "valid": True, "stationary": True, "epoch": 1}
        self.age = 0
        devices = {}
        for manifest in load_manifest(PROFILE.with_suffix(".manifest.json"), "turtlebot3", "companion"):
            provider = Mock()
            provider.describe.return_value = manifest.describe()
            provider.open.return_value = nullcontext(provider)
            devices[manifest.describe()["provider"]] = provider
        self.nav = devices["nav2"]
        self.nav.latest.side_effect = lambda _: (self.now - self.age, self.pose.copy())
        self.nav.start.side_effect = self.start_goal
        self.audio = devices["laptop"]
        self.audio.read_since.return_value = (0, ())
        self.audio.start.side_effect = self.start_audio
        self.plan, _ = plan_from_profile(deployment, list(devices.values()))
        self.plan.robot = "named_places_fixture"
        worker = patch("behavior_controllers.behaviors.voice_session.handler.LiveWorker")
        worker.start()
        self.addCleanup(worker.stop)
        self.runtime()
        self.addCleanup(lambda: self.rt.close())

    def runtime(self):
        self.rt = Runtime(self.plan, None, clock=lambda: self.now, data_dir=self.root)
        self.rt.__enter__()
        self.tools = self.rt.by_name("voice_session").handler.tools

    def start_goal(self, name, goal):
        self.assertEqual(name, "navigate_to")
        self.goal = goal.copy()
        self.handle = Mock()
        self.handle.poll.return_value = {"status": "running"}
        return self.handle

    def start_audio(self, name, args):
        op = Mock()
        op.poll.return_value = {"status": "running"}
        if name == "play_audio":
            self.clip = op
        else:
            self.stream = op
            state = dict(status="running", rendered_frames=0, queued_frames=0, available_frames=24000)
            op.poll.return_value = state
            op.cancel.side_effect = lambda: state.update(status="cancelled")
        return op

    def arrive(self):
        self.pose.update(self.goal)
        self.handle.poll.return_value = {"status": "completed"}
        self.rt.tick()

    def start(self, action, **args):
        return self.rt.start(action, args)

    def teach(self):
        self.pose.update(x=-1.0, yaw=1.0)
        self.assertEqual(self.start("remember_place", name="Desk")["status"], "SUCCESS")
        self.pose.update(x=-2.0, yaw=0.0)

    def send(self, action, call_id, requested=True, wait=False, **args):
        self.call("run_behavior", call_id, name=action, arguments=args, user_requested=requested, wait_for_completion=wait)

    def call(self, tool, call_id, **values):
        item = {"type": "function_call", "name": tool, "call_id": call_id, "arguments": json.dumps(values)}
        self.tools.observe({"delegation_id": call_id, "event": {"type": "response.output_item.done", "item": item}})
        self.tools.observe({"delegation_id": call_id, "event": {"type": "response.completed"}})
        self.rt.tick()
        self.rt.tick()

    def outputs(self):
        replies = {}
        while not self.tools.replies.empty():
            event = self.tools.replies.get_nowait()
            if "item" in event:
                replies[event["item"]["call_id"]] = json.loads(event["item"]["output"])
        return replies

    def test_voice_teach_restart_and_navigate_with_heading(self):
        self.pose.update(x=-1, yaw=1.2)
        self.send("remember_place", "save", name="  My   Desk  ")
        self.assertEqual(self.outputs()["save"]["result"]["name"], "My Desk")
        self.rt.close()
        self.runtime()
        self.pose.update(x=-2, yaw=0)
        self.send("go_to_place", "trip", wait=True, name="my desk")
        self.assertNotIn("trip", self.outputs())
        self.assertEqual(self.goal["yaw"], 1.2)
        self.arrive()
        self.rt.tick()
        self.assertEqual(self.outputs()["trip"]["result"]["destination"], "My Desk")
        self.assertTrue(self.start("where_am_i")["result"]["at"])
        self.send("return_home", "home", wait=True)
        self.assertEqual(self.goal["x"], -2)
        self.arrive()
        self.rt.tick()
        self.assertEqual(self.outputs()["home"]["result"]["destination"], "home")

    def test_direct_requests_and_authority(self):
        for name, args in (("navigate_to", {"x": 1, "y": 1}), ("return_home", {}),
                           ("remember_place", {"name": "a"})):
            self.send(name, name, requested=False, **args)
            self.assertEqual(self.outputs()[name]["status"], "FAILED")
        self.nav.start.assert_not_called()
        self.assertEqual(self.start("list_places")["result"]["names"], ["home"])

    def test_duplicate_tool_call_and_failed_arrival(self):
        self.send("return_home", "trip", wait=True)
        self.handle.poll.return_value = {"status": "failed"}
        self.send("return_home", "trip", wait=True)
        self.assertEqual(self.outputs()["trip"]["status"], "FAILED")
        self.nav.start.assert_called_once()

    def test_each_call_is_validated_independently_when_a_peer_fails_preflight(self):
        self.tools.requests.put([
            {"name": "run_behavior", "call_id": call_id, "arguments": json.dumps({
                "name": action, "arguments": {"name": "unknown"}, "user_requested": True,
            })}
            for call_id, action in (("trip", "go_to_place"), ("save", "remember_place"))
        ])
        self.rt.tick()
        self.rt.tick()
        results = self.outputs()
        self.assertEqual(results["trip"]["status"], "FAILED")
        self.assertEqual(results["save"]["status"], "SUCCESS")
        self.assertEqual(self.start("list_places")["result"]["names"], ["home", "unknown"])

    def test_pose_quality_replacement_and_map_isolation(self):
        self.teach()
        self.assertEqual(self.start("remember_place", name="DESK")["reason"], "replacement_required")
        self.assertEqual(self.start("remember_place", name="DESK", replace=True)["status"], "SUCCESS")
        self.pose["stationary"] = False
        self.assertEqual(self.start("remember_place", name="moving")["reason"], "base_moving")
        self.age = 3
        self.assertEqual(self.start("where_am_i")["reason"], "localization_unavailable")
        self.assertEqual(self.start("remember_place", name="stale")["reason"], "localization_unavailable")
        self.pose["valid"] = False
        self.assertEqual(self.start("list_places")["result"]["names"], ["DESK", "home"])
        self.pose["map_id"] = "different"
        self.assertEqual(self.start("list_places")["result"]["names"], [])

    def test_route_validation_and_loan(self):
        self.teach()
        patrol = self.start("patrol", places=["desk", "home"])
        first = self.handle
        self.assertEqual(self.start("visit_places", places=["desk", "missing"])["reason"], "unknown_place")
        first.cancel.assert_not_called()
        trip = self.start("return_home")
        self.rt.tick()
        first.cancel.assert_called_once()
        self.assertEqual(self.rt.get(patrol["run_id"])["phase"], "SUSPENDED")
        self.arrive()
        self.assertEqual(self.rt.get(trip["run_id"])["status"], "SUCCESS")
        self.rt.tick()
        self.assertEqual(self.goal["x"], -1)
        self.assertEqual(self.rt.get(patrol["run_id"])["phase"], "RUNNING")

    def test_failed_stop_reports_progress(self):
        self.teach()
        run = self.start("visit_places", places=["desk", "home"])
        self.arrive()
        self.rt.tick()
        self.handle.poll.return_value = {"status": "failed"}
        self.rt.tick()
        cause = self.rt.get(run["run_id"])["cause"]
        self.assertEqual((cause["completed_stops"], cause["failed_stop"]), (["Desk"], "home"))

    def test_voice_cancels_suspended_patrol_then_delivery_by_id(self):
        self.teach()
        self.send("patrol", "route", places=["desk", "home"])
        patrol = self.outputs()["route"]["run_id"]
        self.send("deliver_message", "delivery", wait=True, destination="home", message="Dinner")
        self.assertEqual(self.rt.get(patrol)["phase"], "SUSPENDED")
        notice = self.tools.replies.get_nowait()
        self.assertEqual(notice["type"], "session.commentary.append")
        delivery = json.loads(notice["content"])["run_id"]
        self.call("cancel_run", "end-route", run_id=patrol, user_requested=True)
        self.assertEqual(self.rt.get(patrol)["status"], "CANCELLED")
        self.assertEqual(self.rt.get(delivery)["status"], "RUNNING")
        self.handle.cancel.assert_not_called()
        self.call("cancel_run", "end-delivery", run_id=delivery, user_requested=True)
        self.assertEqual(self.outputs()["delivery"]["status"], "CANCELLED")
        self.handle.cancel.assert_called_once()
        self.assertFalse(self.rt.resources.snapshot().get("base.motion"))
        self.assertEqual(self.nav.start.call_count, 2)

    def test_direct_stop_of_studio_and_previous_session_trips(self):
        studio = self.start("navigate_to", x=-1, y=0)["run_id"]
        self.call("list_active_runs", "list")
        runs = self.outputs()["list"]["result"]["runs"]
        self.assertEqual([r["run_id"] for r in runs], [studio])
        self.call("cancel_run", "volunteer", run_id=studio)
        self.assertEqual(self.outputs()["volunteer"]["status"], "FAILED")
        self.call("cancel_run", "stop-studio", run_id=studio, user_requested=True)
        self.assertEqual(self.outputs()["stop-studio"]["status"], "CANCELLED")
        self.call("get_run", "inspect", run_id=studio)
        self.assertEqual(self.outputs()["inspect"]["status"], "CANCELLED")
        self.send("return_home", "home")
        trip = self.outputs()["home"]["run_id"]
        self.rt.by_name("voice_session").handler.connect()
        self.tools = self.rt.by_name("voice_session").handler.tools
        self.call("cancel_run", "auto-old", run_id=trip)
        self.assertEqual(self.outputs()["auto-old"]["status"], "FAILED")
        self.call("cancel_run", "stop-old", run_id=trip, user_requested=True)
        self.assertEqual(self.outputs()["stop-old"]["status"], "CANCELLED")

    def test_nonblocking_trip_and_save_during_motion(self):
        self.send("return_home", "start")
        trip = self.outputs()["start"]
        self.assertEqual(trip["status"], "RUNNING")
        self.send("remember_place", "early", name="Desk")
        self.assertEqual(self.outputs()["early"]["reason"], "base_moving")
        self.arrive()
        self.rt.tick()
        self.call("get_run", "check", run_id=trip["run_id"])
        self.assertEqual(self.outputs()["check"]["result"]["destination"], "home")
        self.send("remember_place", "save", name="Desk")
        self.assertEqual(self.outputs()["save"]["status"], "SUCCESS")

    def test_launch_services_and_unknown_runs_are_protected(self):
        for name in ("voice_session", "scheduler", "named_places", "unknown"):
            run = self.rt.by_name(name)
            self.call("cancel_run", name, run_id=run.id if run else "unknown", user_requested=True)
            self.assertEqual(self.outputs()[name]["status"], "FAILED")
        self.assertTrue(self.rt.ready)

    def test_failed_detour_returns_base_to_active_patrol(self):
        self.teach()
        patrol = self.start("patrol", places=["Desk"])
        trip = self.start("return_home")
        self.handle.poll.return_value = {"status": "failed"}
        self.rt.tick()
        self.rt.tick()
        self.assertEqual(self.rt.get(trip["run_id"])["status"], "FAILED")
        self.assertEqual(self.rt.get(patrol["run_id"])["phase"], "RUNNING")
        self.assertEqual(self.goal["x"], -1)

    def test_map_change_does_not_restart_patrol(self):
        self.teach()
        self.start("patrol", places=["desk"])
        self.start("deliver_message", destination="home", message="Dinner")
        self.pose["epoch"] += 1
        for _ in range(4):
            self.rt.tick()
        self.assertIsNone(self.rt.by_name("patrol"))
        self.assertEqual(self.nav.start.call_count, 2)
        self.assertFalse(hasattr(self, "clip"))

    def test_voice_cancels_only_patrol_during_music(self):
        self.send("play_music", "song", demo=True)
        self.send("patrol", "route", places=["home"])
        replies = self.outputs()
        patrol = replies["route"]["run_id"]
        self.call("cancel_run", "stop", run_id=patrol, user_requested=True)
        self.assertEqual(self.rt.get(patrol)["status"], "CANCELLED")
        self.assertEqual(self.rt.get(replies["song"]["run_id"])["status"], "RUNNING")
        self.stream.cancel.assert_not_called()

    def test_dwell_survives_an_errand_and_default_patrol_repeats(self):
        self.teach()
        patrol = self.start("patrol", places=["Desk"], dwell_s=5)
        self.arrive()
        self.now += 2
        detour = self.start("return_home")
        self.now += 10
        self.rt.cancel(detour["run_id"])
        self.rt.tick()
        self.arrive()
        self.now += 2
        self.rt.tick()
        self.assertEqual(self.nav.start.call_count, 3)
        self.now += 1
        self.rt.tick()
        self.rt.tick()
        self.assertEqual(self.nav.start.call_count, 4)
        self.assertEqual(self.rt.get(patrol["run_id"])["phase"], "RUNNING")

    @patch("behavior_controllers.behaviors.named_places.route.ThreadPoolExecutor")
    def test_delivery_borrows_music_only_at_arrival_and_returns_both_loans(self, pool):
        future = Future()
        future.set_result(np.zeros(240, dtype=np.float32))
        pool.return_value.submit.return_value = future
        self.teach()
        voice = self.rt.by_name("voice_session")
        patrol = self.start("patrol", places=["Desk"])["run_id"]
        song = self.start("play_music", demo=True)["run_id"]
        music = self.stream
        first = music.append.call_args.args[0].copy()
        music.poll.return_value.update(rendered_frames=800, queued_frames=len(first) - 800)
        delivery = self.start("deliver_message", destination="home", message="Dinner")["run_id"]
        self.assertEqual(self.rt.get(song)["phase"], "RUNNING")
        self.assertEqual(self.rt.get(patrol)["phase"], "SUSPENDED")
        self.arrive()
        music.cancel.side_effect = lambda: music.poll.return_value.update(status="cancelled", rendered_frames=1000)
        self.rt.tick()
        music.cancel.assert_called_once()
        self.assertEqual(self.rt.get(song)["phase"], "SUSPENDED")
        resources = self.rt.get(song)["resources"]
        self.assertEqual(resources["borrowed_from"]["audio.output"]["run_id"], voice.id)
        self.assertEqual(resources["lent_to"]["audio.output"]["run_id"], delivery)
        self.assertEqual(self.rt.resources.snapshot()["audio.input"], {voice.id: "read"})
        self.now += 20
        self.clip.poll.return_value = {"status": "completed"}
        self.rt.tick()
        self.rt.tick()
        self.assertEqual(self.rt.get(delivery)["status"], "SUCCESS")
        self.assertEqual(self.rt.get(patrol)["phase"], "RUNNING")
        self.assertEqual(self.rt.get(song)["phase"], "RUNNING")
        self.assertEqual(self.goal["x"], -1)
        resumed = self.stream.append.call_args.args[0]
        np.testing.assert_array_equal(resumed[:len(first)-1000], first[1000:])
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {song: "write"})
        self.rt.cancel(song)
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {voice.id: "write"})

    @patch("behavior_controllers.behaviors.named_places.route.ThreadPoolExecutor")
    def test_unlisted_music_loan_fails_immediately(self, pool):
        future = Future()
        future.set_result(np.zeros(240, dtype=np.float32))
        pool.return_value.submit.return_value = future
        self.plan.entries["play_music"].resources.lends_to.clear()
        song = self.start("play_music", demo=True)
        delivery = self.start("deliver_message", destination="home", message="Dinner")
        self.arrive()
        self.rt.tick()
        receipt = self.rt.get(delivery["run_id"])
        self.assertEqual(receipt["reason"], "announcement_unavailable")
        self.assertIn("speaker was busy", receipt["detail"])
        self.assertFalse(self.rt.resources.snapshot().get("base.motion"))
        self.assertEqual(self.rt.get(song["run_id"])["status"], "RUNNING")
        self.rt.cancel(song["run_id"])
        self.rt.tick()
        self.assertFalse(hasattr(self, "clip"))

    @patch("behavior_controllers.behaviors.named_places.route.ThreadPoolExecutor")
    def test_speech_failure_is_distinct_from_a_busy_speaker(self, pool):
        future = Future()
        future.set_exception(RuntimeError("renderer unavailable"))
        pool.return_value.submit.return_value = future
        self.send("deliver_message", "delivery", wait=True, destination="home", message="Dinner")
        self.arrive()
        self.rt.tick()
        self.rt.tick()
        self.assertEqual(self.outputs()["delivery"]["reason"], "announcement_synthesis_failed")
        self.assertFalse(hasattr(self, "clip"))
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {self.rt.by_name("voice_session").id: "write"})

    def test_unconfirmed_loan_stop_latches_fault(self):
        self.start("patrol", places=["home"])
        self.handle.cancel.side_effect = TimeoutError("stop unconfirmed")
        self.start("deliver_message", destination="home", message="Dinner")
        self.rt.tick()
        self.assertTrue(self.rt.fault)
        self.assertIn("base.motion", self.rt.resources.unsafe_outputs)
        self.assertEqual(self.nav.start.call_count, 1)

    def test_rounds_and_dwell(self):
        self.teach()
        run = self.start("patrol", places=["desk", "home"], rounds=2, dwell_s=1)
        for count, x in enumerate([-1, -2, -1, -2], 1):
            self.assertEqual(self.goal["x"], x)
            self.arrive()
            self.rt.tick()
            self.assertEqual(self.nav.start.call_count, count)
            self.now += 2
            self.rt.tick()
            self.rt.tick()
        self.assertEqual(self.rt.get(run["run_id"])["result"]["rounds"], 2)

    @patch("behavior_controllers.behaviors.named_places.route.ThreadPoolExecutor")
    def test_arrival_only_playback_and_automatic_continuation(self, pool):
        self.teach()
        self.start("patrol", places=["desk", "home"])
        pending = self.handle
        future = Future()
        future.set_result(np.zeros(120, dtype=np.float32))
        pool.return_value.submit.return_value = future
        delivery = self.start("deliver_message", destination="home", message="Dinner")
        pending.cancel.assert_called_once()
        voice = self.rt.by_name("voice_session")
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {voice.id: "write"})
        pool.return_value.submit.assert_not_called()
        self.arrive()
        self.rt.tick()
        self.assertEqual(pool.return_value.submit.call_args.args[1], "Dinner")
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {delivery["run_id"]: "write"})
        self.clip.poll.return_value = {"status": "completed"}
        self.rt.tick()
        self.assertTrue(self.rt.get(delivery["run_id"])["result"]["played"])
        self.assertEqual(self.nav.start.call_count, 2)
        self.rt.tick()
        self.assertEqual(self.goal["x"], -1)
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {voice.id: "write"})
        self.assertEqual(sum(call.args[0] == "play_audio" for call in self.audio.start.call_args_list), 1)
