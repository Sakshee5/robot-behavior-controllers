"""Exercise arbitration and nested claims using an in-process mock provider."""

import unittest
from contextlib import nullcontext
from unittest.mock import Mock

from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import Behavior
from behavior_controllers.schema.composition import Call, parallel
from behavior_controllers.schema.dependencies import DependencyCheck
from behavior_controllers.schema.resources import ResourcePolicy


class Writer(BehaviorHandler):
    def start(self):
        self.operation = self.ctx.start(self.ctx.run.name, {})

    def lend(self, resources, enabled):
        self.ctx.runtime.transfers.append((self.ctx.run.name, resources, enabled))
        if enabled and self.ctx.run.name == "broken":
            raise RuntimeError("cannot pause")


def writer(name, *keys, **policy):
    return Behavior(
        name,
        "ongoing",
        Writer,
        resources=ResourcePolicy(**policy),
        configuration={"keys": keys},
        dependencies=(DependencyCheck("operations", name, "out", "in", "write"),),
    )


class ResourceTests(unittest.TestCase):
    def runtime(self, *specs):
        self.now = 0
        catalog = {spec.name: spec for spec in specs}
        ops = {
            spec.name: {
                "input": "in",
                "output": "out",
                "claims": dict.fromkeys(spec.configuration["keys"], "write"),
            }
            for spec in specs
            if spec.handler
        }
        device = Mock()
        device.describe.return_value = {
            "version": 1,
            "robot_id": "resources",
            "provider": "test",
            "resources": ["a", "b", "c"],
            "operations": ops,
            "streams": {},
        }
        device.open.return_value = nullcontext(device)
        plan = resolve("resources", catalog, catalog, [device])
        runtime = Runtime(plan, None, clock=lambda: self.now)
        runtime.transfers = []
        runtime.__enter__()
        self.addCleanup(runtime.close)
        return runtime

    def test_multiple_loans_and_return(self):
        rt = self.runtime(
            writer("first", "a", "b", lends_to=("dance",)),
            writer("other", "c", lends_to=("dance",)),
            writer("dance", "a", "b", "c", borrows_from=("first", "other")),
        )
        first = rt.start("first")
        rt.start("other")
        original = rt.resources.snapshot()
        dance = rt.start("dance")
        self.assertEqual(rt.get(first["run_id"])["phase"], "SUSPENDED")
        self.assertEqual(rt.transfers[0], ("first", {"a", "b"}, True))
        for key in "abc":
            self.assertEqual(rt.resources.snapshot()[key], {dance["run_id"]: "write"})
        rt.cancel(dance["run_id"])
        self.assertEqual(rt.resources.snapshot(), original)
        self.assertEqual(rt.get(first["run_id"])["phase"], "RUNNING")

    def test_rollback_on_second_lender_failure(self):
        rt = self.runtime(
            writer("first", "a", lends_to=("dance",)),
            writer("broken", "b", lends_to=("dance",)),
            writer("dance", "a", "b", borrows_from=("first", "broken")),
        )
        rt.start("first")
        rt.start("broken")
        original = rt.resources.snapshot()
        self.assertEqual(rt.start("dance")["reason"], "loan_failed")
        self.assertEqual(rt.resources.snapshot(), original)
        self.assertFalse(rt.resources.loans)
        self.assertEqual(rt.transfers[-1], ("first", {"a"}, False))

    def test_delegation_across_generations_and_cancel(self):
        rt = self.runtime(
            writer("left", "a"),
            writer("right", "b"),
            writer("peer", "b"),
            Behavior("inner", "finite", body=Call("left")),
            Behavior("root", "finite", body=parallel(Call("inner"), Call("right"))),
        )
        run = rt.start("root")
        self.assertEqual(len(rt.active), 4)
        self.assertEqual(rt.resources.snapshot()["a"], {run["run_id"]: "write"})
        self.assertEqual(rt.start("peer")["reason"], "resource_busy")
        rt.cancel(run["run_id"])
        self.assertFalse(rt.active)
        self.assertFalse(rt.resources.delegations)
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_siblings_cannot_share_writes(self):
        rt = self.runtime(
            writer("left", "a"),
            writer("right", "a"),
            Behavior("root", "finite", body=parallel(Call("left"), Call("right"))),
        )
        run = rt.start("root")
        self.assertEqual(run["cause"]["reason"], "delegation_conflict")
        self.assertFalse(rt.active)
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_wait_timeout_and_authorized_preemption(self):
        rt = self.runtime(
            writer("low", "a", interruptible_by=("high",)),
            writer("high", "a", interrupts=("low",), priority=4),
            writer("wait", "a", wait=True),
        )
        low = rt.start("low")
        other = rt.start("wait")
        self.now = 5
        rt.tick()
        self.assertEqual(rt.get(other["run_id"])["reason"], "acquisition_timeout")
        high = rt.start("high")
        rt.tick()
        self.assertEqual(rt.get(low["run_id"])["reason"], "interrupted")
        self.assertEqual(rt.get(high["run_id"])["phase"], "RUNNING")
