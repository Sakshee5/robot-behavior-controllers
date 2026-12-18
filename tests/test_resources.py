"""Exercise arbitration and nested claims using an in-process mock provider."""

import unittest
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import Mock

from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import Activation, Behavior, Execution, settings
from behavior_controllers.schema.composition import Call, parallel
from behavior_controllers.schema.dependencies import Dependencies, DependencyCheck
from behavior_controllers.schema.resources import Interrupt, Loan, ResourcePolicy, Resources
from behavior_controllers.schema.triggers import CHILD, EXPLICIT


class Writer(BehaviorHandler):
    def start(self):
        self.operation = self.ctx.start(self.ctx.run.name, {})

    def lend(self, resources, enabled):
        self.ctx.runtime.transfers.append((self.ctx.run.name, resources, enabled))
        if enabled and self.ctx.run.name == "broken":
            raise RuntimeError("cannot pause")


def writer(name, *keys, triggers=(EXPLICIT,), **policy):
    return Behavior(
        name=name,
        execution=Execution(type="ongoing", handler=Writer),
        activation=Activation(triggers=triggers),
        configuration=settings(keys={"type": "array", "items": {"type": "string"}, "default": list(keys)}),
        dependencies=Dependencies(operations=(DependencyCheck("operations", name, "out", "in", "write"),)),
        resources=Resources(policy=ResourcePolicy(**policy)),
    )


class ResourceTests(unittest.TestCase):
    def runtime(self, *specs, loans=(), interrupts=()):
        self.now = 0
        catalog = {spec.name: spec for spec in specs}
        ops = {
            spec.name: {
                "input": "in",
                "output": "out",
                "claims": dict.fromkeys(spec.configuration.values["keys"], "write"),
            }
            for spec in specs
            if spec.execution.handler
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
        plan = resolve("resources", catalog, catalog, [device], loans=loans, interrupts=interrupts)
        runtime = Runtime(plan, None, clock=lambda: self.now)
        runtime.transfers = []
        runtime.__enter__()
        self.addCleanup(runtime.close)
        return runtime

    def test_loan_rules_require_distinct_compatible_roots(self):
        first = writer("first", "a")
        other = writer("other", "a")
        loan = Loan("first", "other")
        for specs, loans, reason in (
            ((first,), (loan,), "distinct enabled roots"),
            ((first,), (Loan("first", "first"),), "distinct enabled roots"),
            ((first, other), (loan, loan), "duplicate loan"),
            ((first, writer("other", "b")), (loan,), "no shared write"),
            ((replace(first, execution=replace(first.execution, handler=BehaviorHandler)), other), (loan,), "must implement lend"),
            ((first, replace(other, activation=Activation(triggers=(CHILD,)))), (loan,), "distinct enabled roots"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.runtime(*specs, loans=loans)

    def test_loans_are_directional_and_local_to_the_profile(self):
        first, other = writer("first", "a"), writer("other", "a")
        rt = self.runtime(first, other, loans=(Loan("first", "other"),))
        entries = rt.plan.describe()["behaviors"]
        self.assertEqual(entries["first"]["resources"]["lends_to"], {"other": ["a"]})
        self.assertEqual(entries["other"]["resources"]["borrows_from"], {"first": ["a"]})
        rt.start("other")
        self.assertEqual(rt.start("first")["reason"], "resource_busy")
        rt.close()
        plain = self.runtime(first, other)
        plain.start("first")
        self.assertEqual(plain.start("other")["reason"], "resource_busy")

    def test_interruption_rules_are_directional_and_profile_owned(self):
        low, high = writer("low", "a"), writer("high", "a")
        rule = Interrupt("high", "low")
        for specs, rules, reason in (
            ((low,), (rule,), "distinct roots"),
            ((low, high), (rule, rule), "duplicate"),
            ((low, writer("high", "b")), (rule,), "no conflicting"),
            ((low, high), (Interrupt("low", "low"),), "distinct roots"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.runtime(*specs, interrupts=rules)
        with self.assertRaisesRegex(ValueError, "also borrow"):
            self.runtime(low, high, loans=(Loan("low", "high"),), interrupts=(rule,))
        rt = self.runtime(low, high, interrupts=(rule,))
        descriptions = rt.plan.describe()["behaviors"]
        permission = {"resources": ["a"], "automatic": False}
        self.assertEqual(descriptions["low"]["resources"]["interruptible_by"], {"high": permission})
        self.assertEqual(descriptions["high"]["resources"]["interrupts"], {"low": permission})
        self.assertNotIn("version", descriptions["high"])
        rt.start("high")
        self.assertEqual(rt.start("low")["reason"], "resource_busy")

    def test_multiple_loans_and_return(self):
        rt = self.runtime(
            writer("first", "a", "b"),
            writer("other", "c"),
            writer("dance", "a", "b", "c"),
            loans=(Loan("first", "dance"), Loan("other", "dance")),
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
            writer("first", "a"),
            writer("broken", "b"),
            writer("dance", "a", "b"),
            loans=(Loan("first", "dance"), Loan("broken", "dance")),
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
            writer("left", "a", triggers=(CHILD,)),
            writer("right", "b", triggers=(CHILD,)),
            writer("peer", "b"),
            Behavior(
                name="inner",
                execution=Execution(composition=Call("left")),
                activation=Activation(triggers=(CHILD,)),
            ),
            Behavior(name="root", execution=Execution(composition=parallel(Call("inner"), Call("right")))),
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
            writer("left", "a", triggers=(CHILD,)),
            writer("right", "a", triggers=(CHILD,)),
            Behavior(name="root", execution=Execution(composition=parallel(Call("left"), Call("right")))),
        )
        run = rt.start("root")
        self.assertEqual(run["cause"]["reason"], "delegation_conflict")
        self.assertFalse(rt.active)
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_wait_timeout_and_authorized_preemption(self):
        rt = self.runtime(
            writer("low", "a"),
            writer("high", "a"),
            writer("wait", "a", wait=True),
            interrupts=(Interrupt("high", "low"),),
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
