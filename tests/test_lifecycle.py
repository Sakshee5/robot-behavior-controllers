"""Deterministic contract tests. No lamp adapter or wall-clock sleeps required."""

import json
import unittest
from dataclasses import replace

from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import (
    Activation,
    Behavior,
    Communication,
    Concurrency,
    Execution,
    Interface,
    Lifecycle,
    Timeouts,
    launch_service,
)
from behavior_controllers.schema.composition import (
    Call,
    Condition,
    fallback,
    loop,
    parallel,
    race,
    retry,
    sequence,
    when,
)
from behavior_controllers.schema.dependencies import Dependencies, DependencyCheck, ready
from behavior_controllers.schema.lifecycle import BehaviorFailure
from behavior_controllers.schema.resources import ResourcePolicy, Resources
from behavior_controllers.schema.triggers import CHILD, EXPLICIT, on_event


class Done(BehaviorHandler):
    def poll(self):
        return self.ctx.run.arguments


class Fail(BehaviorHandler):
    def start(self):
        raise BehaviorFailure("jammed")


class Restore(BehaviorHandler):
    def start(self):
        self.ctx.runtime.neutral = True

    def poll(self):
        return {}


class ContractTests(unittest.TestCase):
    def test_behavior_contract_is_keyword_only_and_order_independent(self):
        with self.assertRaises(TypeError):
            Behavior("sample", "immediate", Done)
        with self.assertRaises(TypeError):
            Execution("immediate", Done)
        with self.assertRaises(TypeError):
            launch_service("worker", BehaviorHandler)
        with self.assertRaises(TypeError):
            ResourcePolicy(True, False)
        spec = Behavior(
            description="Return arguments", execution=Execution(type="immediate", handler=Done), name="sample"
        )
        self.assertEqual(spec.description, "Return arguments")
        self.assertEqual(spec.execution.type, "immediate")
        self.assertIs(spec.execution.handler, Done)

    def test_wrong_dependency_group_identifies_where_the_check_belongs(self):
        with self.assertRaisesRegex(ValueError, "dependencies.services"):
            Dependencies(operations=(ready("producer", "scene.v1"),))

    def runtime(self, *specs, max_depth=16):
        self.now = 0
        catalog = {s.name: s for s in specs}
        plan = resolve("contract", catalog, catalog, [])
        json.dumps(plan.describe())
        rt = Runtime(plan, None, clock=lambda: self.now, max_depth=max_depth)
        rt.__enter__()
        self.addCleanup(rt.close)
        return rt

    def test_sequence_repeated_children_and_causal_tree(self):
        rt = self.runtime(
            Behavior(name="bad", execution=Execution(handler=Fail), activation=Activation(triggers=(CHILD,))),
            Behavior(name="ok", execution=Execution(handler=Done), activation=Activation(triggers=(CHILD,))),
            Behavior(
                name="inner",
                execution=Execution(composition=Call("bad")),
                activation=Activation(triggers=(CHILD,)),
            ),
            Behavior(
                name="main", execution=Execution(composition=sequence(Call("ok"), Call("ok"), Call("inner")))
            ),
        )
        receipt = rt.start("main")
        self.assertEqual(receipt["status"], "FAILED")
        self.assertEqual(len(set(receipt["child_run_ids"])), 3)
        inner = receipt["cause"]
        self.assertEqual(inner["name"], "inner")
        self.assertEqual(inner["cause"]["reason"], "jammed")
        self.assertEqual(inner["cause"]["root_run_id"], receipt["run_id"])
        self.assertEqual(inner["cause"]["parent_run_id"], inner["run_id"])
        self.assertFalse(rt.active)
        json.dumps(receipt)

    def test_conditional_optional_retry_loop_and_fallback(self):
        composition = sequence(
            when(Condition("skip", lambda h: False), Call("bad")),
            Call("bad", optional=True),
            loop(Call("ok"), while_true=Condition("again", lambda h: True), limit=2),
            fallback(retry(Call("bad"), attempts=2), Call("ok")),
        )
        rt = self.runtime(
            Behavior(name="main", execution=Execution(composition=composition)),
            Behavior(name="ok", execution=Execution(handler=Done), activation=Activation(triggers=(CHILD,))),
            Behavior(name="bad", execution=Execution(handler=Fail), activation=Activation(triggers=(CHILD,))),
        )
        run_id = rt.start("main")["run_id"]
        for _ in range(4):
            rt.tick()
        self.assertEqual(rt.get(run_id)["status"], "SUCCESS")
        self.assertEqual(
            [r["name"] for r in rt.history.values()], ["bad", "ok", "ok", "bad", "bad", "ok", "main"]
        )

    def test_parallel_cancel_and_race_drain(self):
        rt = self.runtime(
            Behavior(
                name="wait",
                execution=Execution(type="ongoing", handler=BehaviorHandler),
                activation=Activation(triggers=(CHILD,)),
                concurrency=Concurrency(max_instances=2),
            ),
            Behavior(
                name="win",
                execution=Execution(type="immediate", handler=Done),
                activation=Activation(triggers=(CHILD,)),
            ),
            Behavior(name="both", execution=Execution(composition=parallel(Call("wait"), Call("wait")))),
            Behavior(name="either", execution=Execution(composition=race(Call("wait"), Call("win")))),
        )
        run = rt.start("both")
        self.assertEqual(len(rt.active), 3)
        self.assertEqual(rt.cancel(run["run_id"])["status"], "CANCELLED")
        for key in run["child_run_ids"]:
            self.assertEqual(rt.get(key)["status"], "CANCELLED")
        winner = rt.start("either")
        self.assertEqual(winner["status"], "SUCCESS")
        self.assertEqual(rt.get(winner["child_run_ids"][0])["status"], "CANCELLED")
        self.assertFalse(rt.active)

    def test_preconditions_run_once_at_their_declared_time(self):
        seen = []

        def observe(h):
            seen.append((h.ctx.run.phase, h.ctx.run.acquired, h.ctx.runtime.neutral))
            return True

        rt = self.runtime(
            Behavior(
                name="reset", execution=Execution(handler=Restore), activation=Activation(triggers=(CHILD,))
            ),
            Behavior(
                name="task",
                execution=Execution(handler=Done),
                lifecycle=Lifecycle(
                    setup=Call("reset"),
                    preconditions=(
                        Condition("late", observe, after_setup=True),
                        Condition("early", observe),
                    ),
                ),
            ),
        )
        rt.neutral = False
        self.assertEqual(rt.start("task")["status"], "SUCCESS")
        self.assertEqual(seen, [("VALIDATING", False, False), ("PREPARING", True, True)])

    def test_preconditions_reject_before_reuse_or_replacement(self):
        class Prepared(BehaviorHandler):
            def prepare(self, arguments):
                self.allowed = self.ctx.runtime.allowed
                return "same"

        policies = ("reuse", "replace")
        rt = self.runtime(
            *(
                Behavior(
                    name=policy,
                    execution=Execution(type="ongoing", handler=Prepared),
                    concurrency=Concurrency(policy=policy),
                    lifecycle=Lifecycle(preconditions=(Condition("denied", lambda h: h.allowed),)),
                )
                for policy in policies
            )
        )
        for policy in policies:
            with self.subTest(policy=policy):
                rt.allowed = True
                active = rt.start(policy)
                rt.allowed = False
                rejected = rt.start(policy)
                self.assertEqual(rejected["reason"], "denied")
                self.assertEqual(rejected["category"], "PRECONDITION_FAILURE")
                self.assertEqual(rejected["failure_phase"], "VALIDATING")
                self.assertEqual(rejected["events"], ["validating", "terminated", "denied"])
                rt.tick()
                self.assertEqual(rt.get(active["run_id"])["phase"], "RUNNING")

    def test_after_setup_is_only_for_preconditions(self):
        late = Condition("late", lambda h: True, after_setup=True)
        for options in (
            {"preconditions": (replace(late, after_setup=1),)},
            {"invariants": (late,)},
            {"postconditions": (late,)},
            {"setup": when(late, Call("unused"))},
        ):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "after_setup"):
                self.runtime(
                    Behavior(
                        name="invalid", execution=Execution(handler=Done), lifecycle=Lifecycle(**options)
                    )
                )

    def test_conditions_and_recovery(self):
        condition = Condition("not_neutral", lambda h: h.ctx.runtime.neutral)
        rt = self.runtime(
            Behavior(
                name="reset", execution=Execution(handler=Restore), activation=Activation(triggers=(CHILD,))
            ),
            Behavior(
                name="reject",
                execution=Execution(handler=Done),
                lifecycle=Lifecycle(preconditions=(condition,)),
            ),
            Behavior(
                name="repair",
                execution=Execution(handler=Done),
                lifecycle=Lifecycle(postconditions=(condition,), recovery=Call("reset")),
            ),
            Behavior(
                name="observe",
                execution=Execution(type="ongoing", handler=BehaviorHandler),
                lifecycle=Lifecycle(invariants=(condition,), cleanup=Call("reset")),
            ),
        )
        rt.neutral = False
        self.assertEqual(rt.start("reject")["category"], "PRECONDITION_FAILURE")
        failed = rt.start("repair")
        self.assertEqual(failed["category"], "POSTCONDITION_FAILURE")
        self.assertTrue(failed["recovered"])
        self.assertEqual(rt.health, "DEGRADED")
        run = rt.start("observe")
        rt.neutral = False
        rt.tick()
        self.assertEqual(rt.get(run["run_id"])["category"], "INVARIANT_FAILURE")
        self.assertTrue(rt.neutral)

    def test_unresolved_recovery_blocks_new_work(self):
        rt = self.runtime(
            Behavior(
                name="stuck",
                execution=Execution(type="ongoing", handler=BehaviorHandler),
                activation=Activation(triggers=(CHILD,)),
            ),
            Behavior(
                name="main",
                execution=Execution(handler=Done),
                lifecycle=Lifecycle(
                    recovery=Call("stuck"), postconditions=(Condition("unknown", lambda h: False),)
                ),
                timeouts=Timeouts(recovery_s=1),
            ),
        )
        run = rt.start("main")
        self.assertEqual(run["phase"], "RECOVERING")
        self.now = 2
        rt.tick()
        failed = rt.get(run["run_id"])
        self.assertEqual(failed["reason"], "recovery_timeout")
        self.assertEqual(failed["cause"]["reason"], "unknown")
        self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")
        self.assertFalse(rt.active)
        with self.assertRaises(RuntimeError):
            rt.start("main")

    def test_child_cleanup_failure_supersedes_root_cancellation(self):
        class Broken(BehaviorHandler):
            def close(self):
                raise RuntimeError("cannot stop")

        rt = self.runtime(
            Behavior(
                name="child",
                execution=Execution(type="ongoing", handler=Broken),
                activation=Activation(triggers=(CHILD,)),
            ),
            Behavior(name="root", execution=Execution(type="ongoing", composition=Call("child"))),
        )
        run = rt.start("root")
        failed = rt.cancel(run["run_id"])
        self.assertEqual(failed["status"], "FAILED")
        self.assertEqual(failed["cause"]["reason"], "cancelled")
        self.assertEqual(failed["cause"]["child"]["detail"], "cannot stop")
        self.assertFalse(rt.ready)
        self.assertFalse(rt.active)

    def test_cleanup_timeout_preserves_cancellation(self):
        rt = self.runtime(
            Behavior(
                name="stuck",
                execution=Execution(type="ongoing", handler=BehaviorHandler),
                activation=Activation(triggers=(CHILD,)),
            ),
            Behavior(
                name="main",
                execution=Execution(type="ongoing", handler=BehaviorHandler),
                lifecycle=Lifecycle(cleanup=Call("stuck")),
                timeouts=Timeouts(cleanup_s=1),
            ),
        )
        key = rt.start("main")["run_id"]
        self.assertEqual(rt.cancel(key)["phase"], "FINALIZING")
        self.now = 1
        rt.tick()
        self.assertEqual(rt.get(key)["cause"]["reason"], "cancelled")
        self.assertEqual(rt.get(key)["reason"], "cleanup_timeout")
        self.assertFalse(rt.ready)

    def test_resolve_follows_private_children_but_requires_public_children_in_profile(self):
        catalog = {
            "main": Behavior(
                name="main", execution=Execution(handler=Done), lifecycle=Lifecycle(setup=Call("inner"))
            ),
            "inner": Behavior(
                name="inner",
                execution=Execution(composition=Call("leaf")),
                activation=Activation(triggers=(CHILD,)),
            ),
            "leaf": Behavior(
                name="leaf", execution=Execution(handler=Done), activation=Activation(triggers=(CHILD,))
            ),
        }
        plan = resolve("contract", ["main"], catalog, [])
        self.assertEqual(plan.order, ("leaf", "inner", "main"))
        catalog["leaf"] = Behavior(
            name="leaf",
            execution=Execution(handler=Done),
            activation=Activation(triggers=(EXPLICIT, CHILD)),
        )
        with self.assertRaisesRegex(ValueError, "Unavailable child leaf"):
            resolve("contract", ["main"], catalog, [])
        catalog["leaf"] = Behavior(
            name="leaf",
            execution=Execution(composition=Call("inner")),
            activation=Activation(triggers=(CHILD,)),
        )
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            resolve("contract", ["main"], catalog, [])

    def test_default_allows_only_explicit_starts(self):
        spec = Behavior(name="sample", execution=Execution(type="immediate", handler=Done))
        rt = self.runtime(spec)
        self.assertEqual(rt.start("sample")["trigger"], "explicit")
        self.assertEqual(spec.activation.triggers, (EXPLICIT,))
        with self.assertRaisesRegex(ValueError, "Unavailable child sample"):
            self.runtime(spec, Behavior(name="parent", execution=Execution(composition=Call("sample"))))

    def test_depth_and_cycle_validation(self):
        main = Behavior(
            name="main",
            execution=Execution(composition=Call("inner")),
            activation=Activation(triggers=(EXPLICIT, CHILD)),
        )
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            self.runtime(
                main,
                Behavior(
                    name="inner",
                    execution=Execution(composition=Call("main")),
                    activation=Activation(triggers=(CHILD,)),
                ),
            )
        with self.assertRaisesRegex(ValueError, "Unavailable child"):
            self.runtime(main)
        rt = self.runtime(
            main,
            Behavior(
                name="inner",
                execution=Execution(handler=Done),
                activation=Activation(triggers=(CHILD,)),
            ),
            max_depth=0,
        )
        self.assertEqual(rt.start("main")["cause"]["reason"], "max_depth_exceeded")

    def test_queue_replacement_and_execution_timeout(self):
        waiting = Behavior(
            name="wait",
            execution=Execution(type="ongoing", handler=BehaviorHandler),
            concurrency=Concurrency(policy="queue"),
            timeouts=Timeouts(execution_s=1),
        )
        rt = self.runtime(waiting, replace(waiting, name="swap", concurrency=Concurrency(policy="replace")))
        first = rt.start("wait")
        self.now = 0.5
        second = rt.start("wait")
        self.assertEqual(second["phase"], "ACQUIRING")
        self.now = 1
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["reason"], "execution_timeout")
        self.assertEqual(rt.get(second["run_id"])["phase"], "RUNNING")
        first = rt.start("swap")
        second = rt.start("swap")
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["status"], "CANCELLED")
        self.assertEqual(rt.get(second["run_id"])["phase"], "RUNNING")

    def test_ready_is_checked_on_each_tick_and_before_output_reads(self):
        class Producer(BehaviorHandler):
            available = True

            @property
            def output(self):
                return {}

            def ready(self):
                if self.available is None:
                    raise RuntimeError("offline")
                return self.available

        class Read(Done):
            def prepare(self, arguments):
                return self.ctx.output("producer")

        deps = (ready("producer", "scene.v1"),)
        rt = self.runtime(
            launch_service(
                name="producer",
                handler=Producer,
                communication=Communication(provides="scene.v1"),
                timeouts=Timeouts(ready_s=1),
            ),
            Behavior(
                name="reader", execution=Execution(handler=Read), dependencies=Dependencies(services=deps)
            ),
            Behavior(
                name="monitor",
                execution=Execution(type="ongoing", handler=BehaviorHandler),
                dependencies=Dependencies(services=deps),
            ),
        )
        producer = rt.by_name("producer").handler
        running = rt.start("monitor")
        self.assertEqual(rt.start("reader")["status"], "SUCCESS")
        producer.available = False
        rt.tick()
        self.assertEqual(rt.get(running["run_id"])["reason"], "dependency_failed")
        self.assertEqual(rt.start("reader")["category"], "DEPENDENCY_FAILURE")
        self.assertEqual(rt.start("monitor")["reason"], "dependency_failed")
        producer.available = None
        self.assertIn("offline", rt.start("reader")["detail"])
        producer.available = True
        self.assertEqual(rt.start("reader")["status"], "SUCCESS")

    def test_child_only_policies_and_removed_dependency(self):
        for options in (
            {"concurrency": Concurrency(policy="reuse")},
            {"concurrency": Concurrency(policy="replace")},
            {"resources": Resources(policy=ResourcePolicy(wait=True))},
        ):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "Child-only"):
                self.runtime(
                    Behavior(
                        name="leaf",
                        execution=Execution(handler=Done),
                        activation=Activation(triggers=(CHILD,)),
                        **options,
                    )
                )
        with self.assertRaisesRegex(ValueError, "failed declared check"):
            self.runtime(
                Behavior(
                    name="a",
                    execution=Execution(handler=Done),
                    dependencies=Dependencies(checks=(DependencyCheck("declared", "b"),)),
                ),
                Behavior(name="b", execution=Execution(handler=Done)),
            )
        with self.assertRaisesRegex(ValueError, "cannot accept duplicates"):
            self.runtime(
                launch_service(
                    name="worker",
                    handler=BehaviorHandler,
                    concurrency=Concurrency(policy="queue"),
                    timeouts=Timeouts(ready_s=1),
                )
            )

    def test_overlapping_subscriptions_deliver_once_per_event(self):
        class Sender(Done):
            def start(self):
                self.ctx.emit("seen")
                self.ctx.emit("seen")

        rt = self.runtime(
            Behavior(
                name="sender",
                execution=Execution(handler=Sender),
                communication=Communication(emits={"seen": {"type": "object"}}),
            ),
            Behavior(
                name="both",
                execution=Execution(handler=Done),
                activation=Activation(triggers=(on_event("seen"), on_event("seen", source="sender"))),
            ),
            Behavior(
                name="other",
                execution=Execution(handler=Done),
                activation=Activation(triggers=(on_event("seen"),)),
            ),
        )
        rt.start("sender")
        rt.tick()
        self.assertEqual(
            [r["name"] for r in rt.history.values()], ["sender", "both", "other", "both", "other"]
        )

    def test_event_delivers_payload_on_next_tick(self):
        class Sender(Done):
            def start(self):
                self.ctx.emit("seen", {"id": 5})

        payload = {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}
        rt = self.runtime(
            Behavior(
                name="sender",
                execution=Execution(type="immediate", handler=Sender),
                communication=Communication(emits={"seen": payload}),
            ),
            Behavior(
                name="receiver",
                execution=Execution(type="immediate", handler=Done),
                activation=Activation(triggers=(on_event("seen", source="sender"),)),
                interface=Interface(arguments=payload),
            ),
        )
        sender = rt.start("sender")
        self.assertEqual(len(rt.history), 1)
        rt.tick()
        self.assertEqual([r["name"] for r in rt.history.values()], ["sender", "receiver"])
        receiver = list(rt.history.values())[-1]
        self.assertEqual(receiver["trigger"], "event")
        self.assertEqual(receiver["source_run_id"], sender["run_id"])
        self.assertEqual(receiver["result"], {"id": 5})
        with self.assertRaises(ValueError):
            rt.start("receiver")

    def test_immediate_handler_must_complete_on_first_poll(self):
        rt = self.runtime(
            Behavior(name="incomplete", execution=Execution(type="immediate", handler=BehaviorHandler))
        )
        self.assertEqual(rt.start("incomplete")["reason"], "immediate_result_missing")
        self.assertFalse(rt.active)

    def test_setup_precedes_checks_and_parent_timeout_drains_child(self):
        rt = self.runtime(
            Behavior(
                name="reset", execution=Execution(handler=Restore), activation=Activation(triggers=(CHILD,))
            ),
            Behavior(
                name="ongoing",
                execution=Execution(type="ongoing", handler=BehaviorHandler),
                activation=Activation(triggers=(CHILD,)),
            ),
            Behavior(
                name="task",
                execution=Execution(composition=Call("ongoing")),
                lifecycle=Lifecycle(
                    setup=Call("reset"),
                    preconditions=(
                        Condition("not_neutral", lambda h: h.ctx.runtime.neutral, after_setup=True),
                    ),
                ),
                timeouts=Timeouts(execution_s=2),
            ),
        )
        rt.neutral = False
        run = rt.start("task")
        self.assertTrue(rt.neutral)
        self.assertEqual(run["phase"], "RUNNING")
        self.now = 3
        rt.tick()
        self.assertEqual(rt.get(run["run_id"])["reason"], "execution_timeout")
        self.assertEqual(rt.get(run["child_run_ids"][-1])["status"], "CANCELLED")
        self.assertFalse(rt.active)

    def test_validate_default_arguments_and_result(self):
        spec = Behavior(
            name="sample",
            execution=Execution(type="immediate", handler=Done),
            interface=Interface(
                arguments={"type": "object", "properties": {"n": {"type": "integer", "default": 3}}}
            ),
        )
        rt = self.runtime(
            spec,
            replace(
                spec,
                name="bad",
                interface=replace(spec.interface, result={"type": "object", "required": ["x"]}),
            ),
        )
        self.assertEqual(rt.start("sample")["result"], {"n": 3})
        self.assertEqual(rt.start("sample", {"n": "no"})["category"], "VALIDATION_FAILURE")
        self.assertEqual(rt.start("bad")["category"], "POSTCONDITION_FAILURE")
