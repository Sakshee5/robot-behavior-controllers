"""Verify that a new action needs only a declaration and a profile permission."""

import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from behavior_controllers.behaviors.voice_session_live.live import session_start
from behavior_controllers.behaviors.voice_session_live.tools import BehaviorTools
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import (
    Activation,
    Behavior,
    Communication,
    Execution,
    Timeouts,
    launch_service,
)
from behavior_controllers.schema.triggers import CHILD


class Planner(BehaviorHandler):
    def start(self):
        self.tools = BehaviorTools(self.ctx, "Test robot", "expressive")

    def poll(self):
        if self.ctx.accepting_requests:
            self.tools.service()


class CountBins(BehaviorHandler):
    done = False

    def poll(self):
        if self.done:
            return {"count": 7}


PLANNER = launch_service(name="planner", handler=Planner, timeouts=Timeouts(ready_s=1),
                         communication=Communication(controls_runs=True))
COUNT = Behavior(name="count_bins", description="Count the occupied storage bins.",
                 execution=Execution(handler=CountBins))


class DelegationTests(unittest.TestCase):
    def plan(self, *rules, action=COUNT):
        catalog = {spec.name: spec for spec in (PLANNER, action)}
        return resolve("warehouse", catalog, catalog, [], delegations=rules)

    def test_invalid_permissions(self):
        edge = ("planner", "count_bins")
        for rules in ((edge, edge), (("unknown", "count_bins"),), (("planner", "unknown"),),
                      (("planner", "planner"),), (("count_bins", "planner"),)):
            with self.subTest(rules=rules), self.assertRaisesRegex(ValueError, "Delegation"):
                self.plan(*rules)
        with self.assertRaises(ValueError):
            self.plan(edge, action=replace(COUNT, activation=Activation(triggers=(CHILD,))))

    def test_permissions_are_local_and_enforced_outside_the_model(self):
        edge = ("planner", "count_bins")
        self.assertEqual(self.plan(edge).entries["planner"].delegates, ["count_bins"])
        with Runtime(self.plan(), None) as rt:
            ctx = rt.by_name("planner").handler.ctx
            self.assertEqual(ctx.commands(), {})
            self.assertNotIn("run_behavior", rt.by_name("planner").handler.tools.definitions)
            with self.assertRaisesRegex(ValueError, "Unavailable"):
                ctx.request("count_bins", {}, "guessed")

    def test_new_behavior_can_be_started_watched_and_stopped(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "warehouse" / "laptop.yaml"
            path.parent.mkdir()
            path.write_text("behaviors: [planner, count_bins]\ndelegations:\n"
                            "  - source: planner\n    targets: [count_bins]\n", encoding="utf8")
            deployment = profile(path)
        with Runtime(self.plan(*deployment.delegations), None) as rt:
            tools = rt.by_name("planner").handler.tools
            variant, = tools.definitions["run_behavior"]["parameters"]["anyOf"]
            self.assertEqual(set(variant["properties"]), {"name", "arguments", "wait_for_completion"})
            self.assertEqual(set(tools.definitions["cancel_run"]["parameters"]["properties"]), {"run_id", "name"})
            session = session_start(tools, 24000)["session"]
            self.assertIn("count_bins", session["instructions"])
            self.assertIn(COUNT.description, json.dumps(session["delegation"]))
            self.assertNotIn("go_to_place", json.dumps(session))

            def call(key, tool="run_behavior", **args):
                tools.requests.put([{"name": tool, "arguments": json.dumps(args), "call_id": key}])
                rt.tick()
                rt.tick()
                return results()

            def results():
                outputs = {}
                while not tools.replies.empty():
                    event = tools.replies.get_nowait()
                    if "item" in event:
                        item = event["item"]
                        self.assertNotIn(item["call_id"], outputs)
                        outputs[item["call_id"]] = json.loads(item["output"])
                return outputs

            rejected = call("extra", name="count_bins", unexpected=True)["extra"]
            self.assertEqual(rejected["status"], "FAILED")
            self.assertIsNone(rt.by_name("count_bins"))
            early = call("early", name="count_bins")["early"]
            self.assertEqual(early["status"], "RUNNING")
            self.assertEqual(early["trigger"], "delegated")
            self.assertTrue(rt.get(early["run_id"])["authority"] == "explicit")
            bad_stop = call("bad-stop", "cancel_run", run_id=early["run_id"], unexpected=True)
            self.assertEqual(bad_stop["bad-stop"]["status"], "FAILED")
            self.assertEqual(rt.get(early["run_id"])["status"], "RUNNING")
            self.assertEqual(call("stop", "cancel_run", run_id=early["run_id"])["stop"]["status"], "CANCELLED")
            self.assertEqual(call("wait", name="count_bins", wait_for_completion=True), {})
            active = call("list", "list_active_runs")["list"]["result"]["runs"]
            self.assertEqual([run["name"] for run in active], ["count_bins"])
            rt.by_name("count_bins").handler.done = True
            rt.tick()
            rt.tick()
            final = results()["wait"]
            self.assertEqual(final["result"], {"count": 7})
            self.assertEqual(final["run_id"], active[0]["run_id"])
            self.assertFalse(tools.watching)
