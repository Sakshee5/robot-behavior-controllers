"""Exercise the real profile and voice tools. All devices, time and storage are private to each test."""

import json
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from helpers import RECEIVER, music_selection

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
        receiver = patch(RECEIVER)
        receiver.start()
        self.addCleanup(receiver.stop)
        worker = patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
        worker.start()
        self.addCleanup(worker.stop)
        self.runtime()
        self.addCleanup(lambda: self.rt.close())

    def runtime(self):
        self.rt = Runtime(self.plan, None, clock=lambda: self.now, data_dir=self.root)
        self.rt.__enter__()
        self.tools = self.rt.by_name("voice_session_live").handler.tools

    def start_goal(self, name, goal):
        self.assertEqual(name, "navigate_to")
        self.goal = goal.copy()
        self.handle = Mock()
        self.handle.poll.return_value = {"status": "running"}
        return self.handle

    def start_audio(self, name, args):
        self.assertEqual(name, "stream_audio")
        self.stream = Mock()
        state = dict(status="running", rendered_frames=0, queued_frames=0, available_frames=24000)
        self.stream.poll.return_value = state
        self.stream.cancel.side_effect = lambda: state.update(status="cancelled")
        return self.stream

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

    def send(self, action, call_id, wait=False, **args):
        self.call("run_behavior", call_id, name=action, arguments=args, wait_for_completion=wait)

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

    def test_voice_cannot_start_coordinate_navigation(self):
        self.send("navigate_to", "coordinates", x=1, y=1)
        self.assertEqual(self.outputs()["coordinates"]["status"], "FAILED")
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
                "name": action, "arguments": {"name": "unknown"},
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

    def test_teaching_checks_drive_without_a_public_coordinate_action(self):
        self.rt.close()
        original = profile(PROFILE)
        deployment = replace(original, names=("named_places", "remember_place", "go_to_place"),
                             settings={"named_places": original.settings["named_places"]}, loans=(), delegations=())
        self.plan, _ = plan_from_profile(deployment, [self.nav])
        self.plan.robot = "named_places_fixture"
        self.rt = Runtime(self.plan, None, clock=lambda: self.now, data_dir=self.root)
        self.rt.__enter__()
        self.assertEqual(self.plan.entries["remember_place"].resources.required, {"base.motion": "write"})
        self.teach()
        trip = self.start("go_to_place", name="Desk")
        self.assertEqual(trip["status"], "RUNNING")
        self.assertEqual(self.start("remember_place", name="early")["reason"], "base_moving")
        self.handle.cancel.assert_not_called()
        self.arrive()
        self.assertEqual(self.start("remember_place", name="after")["status"], "SUCCESS")

    def test_pose_only_adapter_can_teach_and_named_trips_require_the_service(self):
        original = profile(PROFILE)
        trip = replace(original, names=("go_to_place",), settings={}, loans=(), delegations=())
        with self.assertRaisesRegex(ValueError, "go_to_place -> named_places: missing from profile"):
            plan_from_profile(trip, [self.nav])
        self.rt.close()
        self.nav.describe.return_value = {**self.nav.describe(), "operations": {}}
        teaching = replace(trip, names=("named_places", "remember_place"))
        self.plan, _ = plan_from_profile(teaching, [self.nav])
        self.plan.robot = "named_places_fixture"
        self.rt = Runtime(self.plan, None, clock=lambda: self.now, data_dir=self.root)
        self.rt.__enter__()
        self.assertEqual(self.plan.entries["remember_place"].resources.required, {})
        self.teach()
        self.nav.start.assert_not_called()

    def test_dwell_requires_stationary_pose_at_the_stop(self):
        for change in ({"stationary": False}, {"x": 9}):
            with self.subTest(change=change):
                self.pose.update(stationary=True, x=-2)
                run = self.start("patrol", places=["home"], rounds=1, dwell_s=2)
                self.arrive()
                self.pose.update(change)
                self.now += 2
                self.rt.tick()
                result = self.rt.get(run["run_id"])
                self.assertEqual(result["reason"], "arrival_unconfirmed")
                self.assertEqual(result["cause"]["failed_stop"], "home")

    def test_per_leg_timeout_and_ongoing_patrol(self):
        self.assertEqual(self.plan.entries["patrol"].spec.execution.type, "ongoing")
        self.rt.close()
        original = profile(PROFILE)
        settings = {**original.settings, "visit_places": {"leg_timeout_s": 4}}
        self.plan, _ = plan_from_profile(replace(original, settings=settings), [self.nav, self.audio])
        self.plan.robot = "named_places_fixture"
        self.runtime()
        run = self.start("visit_places", places=["home", "home"])
        self.now += 3
        self.arrive()
        self.rt.tick()
        self.now += 3
        self.rt.tick()
        self.assertEqual(self.rt.get(run["run_id"])["status"], "RUNNING")
        self.now += 1
        self.rt.tick()
        self.assertEqual(self.rt.get(run["run_id"])["reason"], "navigation_timeout")

    def test_automatic_delegation_cannot_borrow_motion(self):
        patrol = self.start("patrol", places=["home"])
        ctx = self.rt.by_name("voice_session_live").handler.ctx
        ticket = ctx.request("return_home", {}, "notice")
        self.rt.tick()
        self.assertEqual(ticket.receipt()["reason"], "resource_busy")
        self.assertFalse(ticket.receipt()["authority"] == "explicit")
        self.assertEqual(self.rt.get(patrol["run_id"])["phase"], "RUNNING")
        self.handle.cancel.assert_not_called()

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
        ctx = self.rt.by_name("patrol").handler.ctx
        self.assertEqual(ctx.lent_resources, {"base.motion"})
        self.arrive()
        self.assertFalse(ctx.lent_resources)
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

    def test_voice_cancels_suspended_patrol_then_trip_by_id(self):
        self.teach()
        self.send("patrol", "route", places=["desk", "home"])
        patrol = self.outputs()["route"]["run_id"]
        self.send("go_to_place", "trip", wait=True, name="home")
        self.assertEqual(self.rt.get(patrol)["phase"], "SUSPENDED")
        notice = self.tools.replies.get_nowait()
        self.assertEqual(notice["type"], "session.commentary.append")
        trip = json.loads(notice["content"])["run_id"]
        self.call("cancel_run", "end-route", run_id=patrol)
        self.assertEqual(self.rt.get(patrol)["status"], "CANCELLED")
        self.assertEqual(self.rt.get(trip)["status"], "RUNNING")
        self.handle.cancel.assert_not_called()
        self.call("cancel_run", "end-trip", run_id=trip)
        self.assertEqual(self.outputs()["trip"]["status"], "CANCELLED")
        self.handle.cancel.assert_called_once()
        self.assertFalse(self.rt.resources.snapshot().get("base.motion"))
        self.assertEqual(self.nav.start.call_count, 2)

    def test_voice_stops_studio_and_previous_session_trips(self):
        studio = self.start("navigate_to", x=-1, y=0)["run_id"]
        self.call("list_active_runs", "list")
        runs = self.outputs()["list"]["result"]["runs"]
        self.assertEqual([r["run_id"] for r in runs], [studio])
        self.call("cancel_run", "stop-studio", run_id=studio)
        self.assertEqual(self.outputs()["stop-studio"]["status"], "CANCELLED")
        self.call("get_run", "inspect", run_id=studio)
        self.assertEqual(self.outputs()["inspect"]["status"], "CANCELLED")
        self.send("return_home", "home")
        trip = self.outputs()["home"]["run_id"]
        self.rt.by_name("voice_session_live").handler.connect()
        self.tools = self.rt.by_name("voice_session_live").handler.tools
        self.call("cancel_run", "stop-old", run_id=trip)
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
        for name in ("voice_session_live", "scheduler", "named_places", "unknown"):
            run = self.rt.by_name(name)
            self.call("cancel_run", name, run_id=run.id if run else "unknown")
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
        self.start("go_to_place", name="home")
        self.pose["epoch"] += 1
        for _ in range(4):
            self.rt.tick()
        self.assertIsNone(self.rt.by_name("patrol"))
        self.assertEqual(self.nav.start.call_count, 2)

    def test_voice_cancels_only_patrol_during_music(self):
        song = self.start("play_music", **music_selection(self, self.rt))
        self.send("patrol", "route", places=["home"])
        replies = self.outputs()
        patrol = replies["route"]["run_id"]
        self.call("cancel_run", "stop", run_id=patrol)
        self.assertEqual(self.rt.get(patrol)["status"], "CANCELLED")
        self.assertEqual(self.rt.get(song["run_id"])["status"], "RUNNING")
        self.rt.by_name("play_music").handler.worker.close.assert_not_called()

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

    def test_voice_waits_for_arrival_without_taking_the_speaker(self):
        self.teach()
        voice = self.rt.by_name("voice_session_live")
        self.send("go_to_place", "trip", wait=True, name="desk")
        self.assertNotIn("trip", self.outputs())
        self.pose.update(self.goal, stationary=False)
        self.handle.poll.return_value = {"status": "completed"}
        self.rt.tick()
        self.rt.tick()
        self.assertNotIn("trip", self.outputs())
        self.pose["stationary"] = True
        self.rt.tick()
        self.rt.tick()
        reply = self.outputs()["trip"]
        self.assertEqual(reply["status"], "SUCCESS")
        self.assertEqual(reply["result"]["destination"], "Desk")
        self.assertFalse(self.rt.resources.snapshot().get("base.motion"))
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {voice.id: "write"})
        self.audio.start.assert_called_once()
        self.stream.cancel.assert_not_called()

    def test_voice_trip_resumes_patrol_without_interrupting_music(self):
        self.teach()
        patrol = self.start("patrol", places=["Desk"])["run_id"]
        song = self.start("play_music", **music_selection(self, self.rt))["run_id"]
        music = self.rt.by_name("play_music").handler.worker
        self.send("go_to_place", "trip", wait=True, name="home")
        self.assertEqual(self.rt.get(patrol)["phase"], "SUSPENDED")
        self.arrive()
        self.rt.tick()
        self.assertEqual(self.outputs()["trip"]["status"], "SUCCESS")
        self.assertEqual(self.rt.get(patrol)["phase"], "RUNNING")
        self.assertEqual(self.goal["x"], -1)
        self.assertEqual(self.rt.resources.snapshot()["audio.output"], {song: "write"})
        music.close.assert_not_called()

    def test_unconfirmed_loan_stop_latches_fault(self):
        self.start("patrol", places=["home"])
        self.handle.cancel.side_effect = TimeoutError("stop unconfirmed")
        self.start("go_to_place", name="home")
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
