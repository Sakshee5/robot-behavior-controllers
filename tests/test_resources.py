"""Exercise arbitration and nested claims using an in-process mock provider."""

import unittest
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import Mock

from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import (
    Activation,
    Behavior,
    Execution,
    Lifecycle,
    settings,
)
from behavior_controllers.schema.composition import Call, parallel
from behavior_controllers.schema.dependencies import Dependencies, DependencyCheck
from behavior_controllers.schema.lifecycle import BehaviorFailure
from behavior_controllers.schema.resources import (
    Interrupt,
    Loan,
    ResourcePolicy,
    Resources,
)
from behavior_controllers.schema.triggers import CHILD, EXPLICIT, LAUNCH


class Writer(BehaviorHandler):
    def start(self):
        self.loan_views = []
        self.operation = self.ctx.start(self.ctx.run.name, {})

    def suspend(self, resources):
        self.loan_views.append(("suspend", resources, self.ctx.lent_resources))
        self.ctx.runtime.transfers.append((self.ctx.run.name, resources, True))
        if self.ctx.run.name == "broken":
            raise RuntimeError("cannot pause")

    def resume(self, resources):
        self.loan_views.append(("resume", resources, self.ctx.lent_resources))
        self.ctx.runtime.transfers.append((self.ctx.run.name, resources, False))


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
            ((replace(first, execution=replace(first.execution, handler=BehaviorHandler)), other), (loan,), "must implement suspend"),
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

    def test_voluntary_suspension_requires_explicit_opt_in_even_for_lenders(self):
        rt = self.runtime(writer("owner", "a"), writer("borrower", "a"),
                          loans=(Loan("owner", "borrower"),))
        owner = rt.start("owner")["run_id"]
        handler = rt.by_name("owner").handler
        operation = handler.operation
        with self.assertRaisesRegex(BehaviorFailure, "invalid_suspension"):
            handler.ctx.suspend()
        operation.cancel.assert_not_called()
        self.assertEqual(rt.get(owner)["resources"]["held"], {"a": "write"})
        borrower = rt.start("borrower")["run_id"]
        self.assertEqual(handler.ctx.suspension_reason, "loan")
        rt.cancel(borrower)
        self.assertEqual(rt.get(owner)["phase"], "RUNNING")

    def test_suspendable_does_not_require_lender_hooks(self):
        task = replace(writer("task", "a"), execution=Execution(handler=BehaviorHandler),
                       lifecycle=Lifecycle(suspendable=True))
        rt = self.runtime(task)
        key = rt.start("task")["run_id"]
        ctx = rt.by_name("task").handler.ctx
        ctx.suspend()
        self.assertEqual(rt.get(key)["phase"], "SUSPENDED")
        ctx.resume()
        self.assertEqual(rt.get(key)["phase"], "RUNNING")

    def test_suspended_reader_cannot_use_a_released_stream(self):
        device = Mock()
        device.open.return_value = nullcontext(device)
        device.describe.return_value = {
            "version": 1, "robot_id": "resources", "provider": "test", "resources": ["a"],
            "streams": {"sample": {"output": "out", "claims": {"a": "read"}}},
            "operations": {"change": {"input": "in", "output": "out", "claims": {"a": "write"}}},
        }
        reader = Behavior(
            name="reader", execution=Execution(handler=BehaviorHandler), lifecycle=Lifecycle(suspendable=True),
            dependencies=Dependencies(streams=(DependencyCheck("streams", "sample", "out"),)),
        )
        catalog = {"reader": reader, "change": writer("change", "a")}
        with Runtime(resolve("resources", catalog, catalog, [device])) as rt:
            rt.start("reader")
            ctx = rt.by_name("reader").handler.ctx
            ctx.suspend()
            change = rt.start("change")
            self.assertEqual(change["resources"]["held"], {"a": "write"})
            device.reset_mock()
            for read, args in ((ctx.latest, ()), (ctx.read_since, (None,))):
                with self.assertRaises(BehaviorFailure) as denied:
                    read("sample", *args)
                self.assertEqual(denied.exception.reason, "claim_missing")
            device.latest.assert_not_called()
            device.read_since.assert_not_called()
            rt.cancel(change["run_id"])
            ctx.resume()
            ctx.latest("sample")
            device.latest.assert_called_once_with("sample")

    def test_suspended_cancellation_runs_resource_free_cleanup(self):
        calls = []

        class Step(BehaviorHandler):
            def poll(self):
                calls.append(self.ctx.run.name)
                return {}

        task = replace(writer("task", "a"), lifecycle=Lifecycle(
            suspendable=True, setup=Call("prepare"), cleanup=Call("finish"),
        ))
        prepare = replace(writer("prepare", "b", triggers=(CHILD,)), execution=Execution(handler=Step))
        finish = replace(writer("finish", triggers=(CHILD,)), execution=Execution(handler=Step),
                         dependencies=Dependencies())
        rt = self.runtime(task, prepare, finish)
        key = rt.start("task")["run_id"]
        rt.by_name("task").handler.ctx.suspend()
        self.assertEqual(rt.cancel(key)["status"], "CANCELLED")
        self.assertEqual(calls, ["prepare", "finish"])

    def test_validate_suspendable_at_resolution(self):
        task = replace(writer("task", "a"), lifecycle=Lifecycle(suspendable=True))
        for flag in (1, None, "false"):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "suspendable.*boolean"):
                self.runtime(replace(task, lifecycle=Lifecycle(suspendable=flag)))
        for spec in (
            replace(task, execution=Execution(type="immediate", handler=Writer)),
            replace(task, execution=Execution(composition=Call("child"))),
            replace(task, execution=replace(task.execution, controls_rest=True)),
            replace(task, activation=Activation(triggers=(LAUNCH,))),
            replace(task, activation=Activation(triggers=(CHILD,))),
            replace(task, activation=Activation(triggers=(EXPLICIT, CHILD))),
        ):
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, "suspendable.*root handler"):
                self.runtime(spec)

    def test_voluntary_suspend_releases_mixed_claims_and_resumes_against_current_owners(self):
        task_spec = replace(writer("task", "a", "b"), lifecycle=Lifecycle(suspendable=True))
        rt = self.runtime(writer("original", "a"), task_spec,
                          writer("replacement", "a"), writer("blocker", "b"),
                          loans=(Loan("original", "task"), Loan("replacement", "task")))
        original = rt.start("original")
        key = rt.start("task")["run_id"]
        task = rt.by_name("task")
        ctx = task.handler.ctx
        operation = task.handler.operation
        ctx.suspend()
        operation.cancel.assert_called_once()
        self.assertEqual(rt.get(key)["suspension_reason"], "voluntary")
        self.assertFalse(rt.get(key)["resources"]["held"])
        self.assertFalse(rt.resources.loans)
        self.assertEqual(rt.get(original["run_id"])["phase"], "RUNNING")
        self.assertIsNotNone(rt.resources.free_period("b"))
        with self.assertRaisesRegex(BehaviorFailure, "operation_outside_execution"):
            ctx.start("task", {})

        rt.cancel(original["run_id"])
        replacement = rt.start("replacement")
        blocker = rt.start("blocker")
        before = rt.resources.snapshot()
        with self.assertRaises(BehaviorFailure) as busy:
            ctx.resume()
        self.assertEqual(busy.exception.reason, "resource_busy")
        self.assertEqual(rt.resources.snapshot(), before)
        self.assertEqual(rt.get(replacement["run_id"])["phase"], "RUNNING")
        rt.cancel(blocker["run_id"])
        rt.tick()
        self.assertEqual(ctx.suspension_reason, "voluntary")
        ctx.resume()
        self.assertIs(rt.by_name("task"), task)
        self.assertIs(task.handler.ctx, ctx)
        self.assertEqual(rt.get(key)["phase"], "RUNNING")
        self.assertEqual(rt.get(key)["resources"]["held"], {"a": "write", "b": "write"})
        self.assertEqual(rt.get(replacement["run_id"])["suspension_reason"], "loan")
        rt.cancel(key)
        self.assertEqual(rt.get(replacement["run_id"])["phase"], "RUNNING")

    def test_borrower_return_only_resumes_loan_suspension(self):
        lender = replace(writer("owner", "a"), lifecycle=Lifecycle(suspendable=True))
        rt = self.runtime(lender, writer("borrower", "a"),
                          loans=(Loan("owner", "borrower"),))
        owner = rt.start("owner")["run_id"]
        borrower = rt.start("borrower")["run_id"]
        ctx = rt.by_name("owner").handler.ctx
        self.assertEqual(ctx.suspension_reason, "loan")
        with self.assertRaisesRegex(BehaviorFailure, "invalid_resume"):
            ctx.resume()
        with self.assertRaisesRegex(BehaviorFailure, "invalid_suspension"):
            ctx.suspend()
        self.assertEqual(rt.get(borrower)["resources"]["held"], {"a": "write"})
        rt.cancel(borrower)
        self.assertEqual(rt.get(owner)["phase"], "RUNNING")
        self.assertEqual(rt.transfers, [("owner", {"a"}, True), ("owner", {"a"}, False)])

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

    def test_cancel_suspended_lender_preserves_the_current_writer(self):
        for cancelled in ("voice", "song"):
            with self.subTest(cancelled=cancelled):
                rt = self.runtime(writer("voice", "a"), writer("song", "a"), writer("clip", "a"),
                                  loans=(Loan("voice", "song"), Loan("song", "clip")))
                ids = {name: rt.start(name)["run_id"] for name in ("voice", "song", "clip")}
                contexts = {name: rt.by_name(name).handler.ctx for name in ids}
                self.assertEqual(contexts["voice"].lent_resources, {"a"})
                self.assertEqual(contexts["song"].lent_resources, {"a"})
                self.assertFalse(contexts["clip"].lent_resources)
                rt.cancel(ids[cancelled])
                self.assertFalse(contexts[cancelled].lent_resources)
                remaining = "voice" if cancelled == "song" else "song"
                self.assertEqual(rt.resources.snapshot()["a"], {ids["clip"]: "write"})
                self.assertEqual(rt.get(ids[remaining])["phase"], "SUSPENDED")
                self.assertEqual(contexts[remaining].lent_resources, {"a"})
                self.assertEqual(rt.get(ids["clip"])["resources"]["borrowed_from"]["a"]["name"], remaining)
                rt.cancel(ids["clip"])
                self.assertEqual(rt.resources.snapshot()["a"], {ids[remaining]: "write"})
                self.assertEqual(rt.get(ids[remaining])["phase"], "RUNNING")
                self.assertFalse(rt.resources.loans)
                self.assertEqual(rt.transfers, [("voice", {"a"}, True), ("song", {"a"}, True),
                                                (remaining, {"a"}, False)])
                rt.close()

    def test_lender_stays_suspended_until_all_outputs_return(self):
        rt = self.runtime(writer("both", "a", "b"), writer("left", "a"), writer("right", "b"),
                          loans=(Loan("both", "left"), Loan("both", "right")))
        both, left, right = (rt.start(name)["run_id"] for name in ("both", "left", "right"))
        handler = rt.by_name("both").handler
        snapshot = handler.ctx.lent_resources
        self.assertIsInstance(snapshot, frozenset)
        self.assertEqual(snapshot, {"a", "b"})
        rt.cancel(left)
        self.assertEqual(handler.ctx.lent_resources, {"b"})
        self.assertEqual(handler.ctx.lent_resources, set(rt.get(both)["resources"]["lent_to"]))
        self.assertEqual(rt.get(both)["phase"], "SUSPENDED")
        self.assertEqual(rt.get(both)["resources"]["held"], {"a": "write"})
        rt.cancel(right)
        self.assertEqual(rt.get(both)["phase"], "RUNNING")
        self.assertFalse(handler.ctx.lent_resources)
        self.assertEqual(snapshot, {"a", "b"})
        self.assertEqual(handler.loan_views, [
            ("suspend", {"a"}, set()),
            ("suspend", {"b"}, {"a"}),
            ("resume", {"a"}, {"b"}),
            ("resume", {"b"}, set()),
        ])

    def test_rollback_preserves_another_output_lent_by_the_same_run(self):
        rt = self.runtime(
            writer("both", "a", "b"), writer("left", "a"), writer("broken", "c"), writer("pair", "b", "c"),
            loans=(Loan("both", "left"), Loan("both", "pair"), Loan("broken", "pair")),
        )
        both, left, _ = (rt.start(name)["run_id"] for name in ("both", "left", "broken"))
        handler = rt.by_name("both").handler
        before = rt.resources.snapshot()
        self.assertEqual(rt.start("pair")["reason"], "loan_failed")
        self.assertEqual(rt.resources.snapshot(), before)
        self.assertEqual(handler.loan_views[-2:], [
            ("suspend", {"b"}, {"a"}),
            ("resume", {"b"}, {"a"}),
        ])
        self.assertFalse(rt.by_name("broken").handler.ctx.lent_resources)
        self.assertEqual(handler.ctx.lent_resources, {"a"})
        self.assertEqual(rt.get(both)["phase"], "SUSPENDED")
        rt.cancel(left)
        self.assertFalse(handler.ctx.lent_resources)
        self.assertEqual(rt.get(both)["phase"], "RUNNING")

    def test_unconfirmed_nested_stop_does_not_restart_either_lender(self):
        rt = self.runtime(writer("voice", "a"), writer("song", "a"), writer("clip", "a"),
                          loans=(Loan("voice", "song"), Loan("song", "clip")))
        rt.start("voice")
        rt.start("song")
        clip = rt.start("clip")
        handle = rt.by_name("clip").handler.operation = Mock()
        handle.cancel.side_effect = TimeoutError("cannot stop")
        rt.cancel(clip["run_id"])
        rt.tick()
        self.assertTrue(rt.fault)
        self.assertEqual(rt.resources.unsafe_outputs, {"a"})
        self.assertFalse(rt.resources.loans)
        self.assertEqual(rt.transfers, [("voice", {"a"}, True), ("song", {"a"}, True)])

    def test_rollback_preserves_existing_loan(self):
        rt = self.runtime(writer("voice", "a"), writer("song", "a"), writer("broken", "b"),
                          writer("clip", "a", "b"),
                          loans=(Loan("voice", "song"), Loan("song", "clip"), Loan("broken", "clip")))
        voice, song, _ = (rt.start(name)["run_id"] for name in ("voice", "song", "broken"))
        self.assertEqual(rt.start("clip")["reason"], "loan_failed")
        self.assertEqual(rt.transfers[-1], ("song", {"a"}, False))
        self.assertEqual(rt.get(song)["resources"]["borrowed_from"]["a"]["run_id"], voice)
        self.assertEqual(rt.resources.snapshot()["a"], {song: "write"})
        rt.cancel(song)
        self.assertEqual(rt.get(voice)["phase"], "RUNNING")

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

    def test_unconfirmed_loan_stop_rolls_back_only_the_independent_lender(self):
        rt = self.runtime(writer("first", "a"), writer("second", "b"), writer("dance", "a", "b"),
                          loans=(Loan("first", "dance"), Loan("second", "dance")))
        rt.start("first")
        rt.start("second")
        second = rt.by_name("second").handler
        second.operation = Mock()
        second.operation.cancel.side_effect = [TimeoutError("unconfirmed"), None]
        second.suspend = Mock(side_effect=lambda keys: second.close())
        second.resume = Mock()
        self.assertEqual(rt.start("dance")["reason"], "loan_failed")
        self.assertFalse(rt.ready)
        self.assertEqual(rt.resources.unsafe_outputs, {"b"})
        second.suspend.assert_called_once_with(frozenset({"b"}))
        second.resume.assert_not_called()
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
