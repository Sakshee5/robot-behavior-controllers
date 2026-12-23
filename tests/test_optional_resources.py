"""Optional adapter operations on ordinary root handlers, without hardware."""

import unittest
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import Mock

from behavior_adapter import schemas
from behavior_controllers.behaviors.idle_motion import SPEC as IDLE
from behavior_controllers.behaviors.scheduler import SPEC as SCHEDULER
from behavior_controllers.explorer import catalog
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import (
    Activation,
    Behavior,
    Communication,
    Execution,
    Lifecycle,
    Timeouts,
    launch_service,
)
from behavior_controllers.schema.composition import Call, Condition, parallel
from behavior_controllers.schema.dependencies import Dependencies, operation, stream
from behavior_controllers.schema.lifecycle import BehaviorFailure
from behavior_controllers.schema.resources import Interrupt, Loan, ResourcePolicy, Resources
from behavior_controllers.schema.triggers import CHILD, EXPLICIT, on_event


def op(name, optional=False):
    return operation(name, output="out", access="write", acquisition="optional" if optional else "required")


class Actor(BehaviorHandler):
    def start(self):
        self.trace = self.ctx.runtime.trace
        self.trace.append(("start", self.ctx.run.name))
        for check in self.ctx.run.spec.dependencies:
            if check.acquisition == "required":
                self.operation = self.ctx.start(check.name, {})

    def poll(self):
        for name in self.ctx.run.entry.resources.optional:
            self.ctx.try_start(name, {})

    def suspend(self, keys):
        self.trace.append(("suspend", keys))
        super().close()

    def resume(self, keys):
        self.trace.append(("resume", keys))


def actor(name, *required, optional=(), **kwargs):
    deps = tuple(op(key) for key in required) + tuple(op(key, True) for key in optional)
    return Behavior(
        name=name,
        execution=Execution(type="ongoing", handler=Actor),
        dependencies=Dependencies(operations=deps),
        **kwargs,
    )


BACKGROUND = actor("background", "main", optional=("move",))
FOREGROUND = actor("foreground", "move")
MOTION = "lamp.motion"


class OptionalTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.trace = []
        self.handles = {}
        self.device = Mock()
        self.device.open.return_value = nullcontext(self.device)
        self.device.start.side_effect = self.start_operation
        claims = {
            "main": {"a": "write"}, "move": {MOTION: "write"}, "lamp": {"b": "write"},
            "both": {MOTION: "write", "b": "write"}, "all": {"a": "write", MOTION: "write"},
            "aim": {"c": "read", MOTION: "write"}, "watch": {"c": "read", "b": "write"},
            "camera": {"c": "write"},
        }
        ops = {name: dict(input=schemas.EMPTY, output="out", claims=group) for name, group in claims.items()}
        ops["idle_shift"] = dict(input=schemas.IDLE_SHIFT, output=schemas.PLAYBACK, claims=claims["move"])
        self.device.describe.return_value = dict(
            version=1, robot_id="optional", provider="device", resources=[MOTION, "a", "b", "c"],
            operations=ops, streams={},
        )

    def start_operation(self, name, args):
        self.trace.append(("adapter", name))
        handle = self.handles[name] = Mock()
        handle.poll.return_value = {"status": "running"}
        handle.cancel.side_effect = lambda: self.trace.append(("stop", name))
        return handle

    def plan(self, *specs, **rules):
        entries = {s.name: s for s in specs}
        return resolve("optional", entries, entries, [self.device], **rules)

    def runtime(self, *specs, **rules):
        rt = Runtime(self.plan(*specs, **rules), None, clock=lambda: self.now)
        rt.trace = self.trace
        rt.__enter__()
        self.addCleanup(rt.close)
        return rt

    def test_voluntary_suspension_cancels_optional_work_and_preserves_handler(self):
        rt = self.runtime(replace(BACKGROUND, lifecycle=Lifecycle(suspendable=True)), FOREGROUND)
        key = rt.start("background")["run_id"]
        handler = rt.by_name("background").handler
        handler.poll = Mock(return_value=None)  # Monitor without requesting the effect again.
        handler.ctx.suspend()
        self.handles["move"].cancel.assert_called_once()
        self.handles["main"].cancel.assert_called_once()
        self.assertEqual(rt.get(key)["resources"]["held"], {})
        with self.assertRaisesRegex(BehaviorFailure, "operation_outside_execution"):
            handler.ctx.try_start("move", {})
        other = rt.start("foreground")["run_id"]
        handler.poll.assert_called_once()
        self.assertEqual(rt.get(other)["phase"], "RUNNING")
        handler.close = Mock()
        self.assertEqual(rt.cancel(key)["status"], "CANCELLED")
        handler.close.assert_called_once()
        self.assertEqual(rt.get(other)["resources"]["held"], {MOTION: "write"})

    def test_plan_separates_claims_and_explorer_explains_them(self):
        plan = self.plan(BACKGROUND, SCHEDULER, IDLE)
        spec = plan.describe()["behaviors"]["background"]
        self.assertEqual(spec["resources"]["required"], {"a": "write"})
        self.assertEqual(spec["resources"]["optional"], {"move": {MOTION: "write"}})
        self.assertEqual(spec["dependencies"]["operations"][1]["acquisition"], "optional")
        self.assertEqual(spec["dependencies"]["operations"][1]["availability"], "required")
        entries = catalog(plan)["entries"]
        self.assertIn("optional operations", entries["background"]["features"])
        self.assertIn("yield_to_optional", entries["idle_motion"]["features"])

    def test_optional_interface_with_required_acquisition(self):
        spec = replace(
            FOREGROUND,
            dependencies=Dependencies(operations=(replace(op("move"), availability="optional"),)),
        )
        self.assertEqual(self.plan(spec).entries[spec.name].resources.required, {MOTION: "write"})
        del self.device.describe.return_value["operations"]["move"]
        entry = self.plan(spec).entries[spec.name]
        self.assertNotIn("move", entry.bindings)
        self.assertEqual(entry.resources.required, {})
        self.assertEqual(self.runtime(spec).start(spec.name)["reason"], "operation_unavailable")

    def test_unavailable_effect_is_safe_to_request_and_stop(self):
        spec = replace(
            BACKGROUND,
            dependencies=Dependencies(
                operations=(
                    op("main"),
                    replace(op("absent", True), availability="optional"),
                )
            ),
        )
        rt = self.runtime(spec)
        receipt = rt.start(spec.name)
        run = rt.active[receipt["run_id"]]
        ctx = run.handler.ctx
        self.assertFalse(ctx.available("absent"))
        self.assertIsNone(ctx.try_start("absent", {}))
        self.assertFalse(run.optional_requests)
        ctx.stop_optional("absent")
        rt.tick()
        self.assertFalse(run.optional_errors)
        self.assertEqual(rt.resources.snapshot(), {"a": {run.id: "write"}})

    def test_invalid_declarations_and_overlaps(self):
        child = replace(FOREGROUND, activation=Activation(triggers=(CHILD,)))
        for bad, error in (
            (actor("x", optional=("absent",)), "interface missing"),
            (replace(BACKGROUND, dependencies=Dependencies(operations=(replace(op("move"), availability="bad"),))), "availability"),
            (replace(
                 BACKGROUND,
                 dependencies=Dependencies(streams=(replace(stream("x", "out"), availability="optional"),)),
             ),
             "Only operations"),
            (actor("x", optional=("move", "move")), "duplicate operation"),
            (actor("x", optional=("move", "both")), "overlapping"),
            (actor("x", "main", optional=("all",)), "overlapping"),
            (replace(BACKGROUND, dependencies=Dependencies(operations=(replace(op("move"), acquisition="bad"),))), "acquisition"),
            (replace(
                 BACKGROUND,
                 dependencies=Dependencies(streams=(replace(stream("x", "out"), acquisition="optional"),)),
             ), "write operations"),
            (replace(BACKGROUND, execution=replace(BACKGROUND.execution, type="immediate")), "root handler"),
            (replace(BACKGROUND, activation=Activation(triggers=(EXPLICIT, CHILD))), "root handler"),
            (launch_service(
                 name="service",
                 handler=Actor,
                 dependencies=Dependencies(operations=(op("move", True),)),
                 timeouts=Timeouts(ready_s=1),
             ), "root handler"),
            (Behavior(
                 name="tree",
                 execution=Execution(composition=Call("foreground")),
                 dependencies=Dependencies(operations=(op("lamp", True),)),
             ), "root handler"),
            (replace(BACKGROUND, lifecycle=Lifecycle(cleanup=Call("foreground", on_failure="continue"))), "overlapping"),
            (replace(BACKGROUND, lifecycle=Lifecycle(setup=Call("foreground"))), "overlapping"),
            (replace(
                 BACKGROUND,
                 lifecycle=Lifecycle(recovery=Call("foreground"), postconditions=(Condition("ok", lambda h: True),)),
             ), "overlapping"),
            (replace(BACKGROUND, resources=Resources(policy=ResourcePolicy(yield_to_optional=True))), "finite root"),
            (replace(
                 BACKGROUND,
                 execution=replace(BACKGROUND.execution, type="finite"),
                 resources=Resources(policy=ResourcePolicy(yield_to_optional=True)),
             ), "yielding"),
        ):
            with self.subTest(error=error, name=bad.name), self.assertRaisesRegex(ValueError, error):
                self.plan(child, bad)

    def test_optional_only_overlap_cannot_authorize_loan_or_interrupt(self):
        with self.assertRaisesRegex(ValueError, "no shared write"):
            self.plan(BACKGROUND, FOREGROUND, loans=(Loan("background", "foreground"),))
        with self.assertRaisesRegex(ValueError, "no conflicting claim"):
            self.plan(BACKGROUND, FOREGROUND, interrupts=(Interrupt("foreground", "background"),))
        with self.assertRaisesRegex(ValueError, "yielding"):
            self.plan(SCHEDULER, IDLE, FOREGROUND, loans=(Loan("foreground", "idle_motion"),))

    def test_busy_start_no_wait_unauthorized_use_and_late_grant(self):
        rt = self.runtime(
            replace(BACKGROUND, resources=Resources(policy=ResourcePolicy(wait=True))), FOREGROUND
        )
        other = rt.start("foreground")
        run = rt.start("background")
        ctx = rt.by_name("background").handler.ctx
        self.assertEqual(run["phase"], "RUNNING")
        self.assertEqual(run["resources"]["optional_held"], [])
        with self.assertRaisesRegex(BehaviorFailure, "optional_operation"):
            ctx.start("move", {})
        self.now = 10
        rt.tick()
        self.assertFalse(ctx.has_optional("move"))
        rt.cancel(other["run_id"])
        rt.tick()
        self.assertTrue(ctx.has_optional("move"))
        self.assertEqual(rt.resources.snapshot()[MOTION], {run["run_id"]: "write"})
        self.assertEqual(rt.get(run["run_id"])["resources"]["optional_held"], ["move"])
        self.assertEqual(self.trace.count(("start", "background")), 1)

    def test_automatic_preemption_stops_handle_first_then_reacquires(self):
        auto = replace(FOREGROUND, activation=Activation(triggers=(on_event("alert"),)))
        rt = self.runtime(
            replace(BACKGROUND, communication=Communication(emits={"alert": {"type": "object"}})), auto
        )
        run = rt.start("background")
        owner = rt.by_name("background")
        owner.handler.ctx.emit("alert")
        rt.tick()
        self.assertEqual(self.trace[-3:], [("stop", "move"),
                                          ("start", "foreground"), ("adapter", "move")])
        self.assertEqual(owner.phase, "RUNNING")
        self.assertFalse(owner.optional_handles)
        self.handles["main"].cancel.assert_not_called()
        self.assertFalse(rt.resources.loans)
        rt.cancel(rt.by_name("foreground").id)
        rt.tick()
        rt.tick()
        self.assertEqual(rt.get(run["run_id"])["events"].count("acquired:move"), 2)
        done = rt.cancel(run["run_id"])
        self.assertEqual(done["events"].count("relinquished:move"), 2)
        self.assertEqual(done["resources"]["optional_held"], [])
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_whole_group_or_nothing_and_stable_optional_owner(self):
        rt = self.runtime(actor("one", optional=("both",)), actor("two", optional=("move",)),
                          actor("busy", "lamp"), FOREGROUND)
        busy = rt.start("busy")
        one = rt.start("one")
        self.assertIsNotNone(rt.resources.free_period(MOTION))
        two = rt.start("two")
        rt.cancel(busy["run_id"])
        rt.tick()
        self.assertEqual(rt.get(one["run_id"])["resources"]["optional_held"], [])
        self.assertEqual(rt.get(two["run_id"])["resources"]["optional_held"], ["move"])
        rt.cancel(two["run_id"])
        rt.tick()
        self.assertEqual(rt.get(one["run_id"])["resources"]["optional_held"], ["both"])
        rt.start("foreground")
        self.assertIsNotNone(rt.resources.free_period("b"))
        self.assertEqual(self.trace.count(("stop", "both")), 1)

    def test_existing_handle_is_reused_and_direct_start_is_forbidden(self):
        rt = self.runtime(actor("one", optional=("move", "lamp")), FOREGROUND)
        one = rt.start("one")
        first = self.handles["move"]
        ctx = rt.by_name("one").handler.ctx
        self.assertIs(ctx.try_start("move", {}), first)
        with self.assertRaisesRegex(BehaviorFailure, "optional_operation"):
            ctx.start("move", {})
        with self.assertRaisesRegex(BehaviorFailure, "not_optional"):
            ctx.try_start("missing", {})
        rt.tick()
        first.cancel.assert_not_called()
        rt.start("foreground")
        first.cancel.assert_called_once()
        self.assertEqual(rt.get(one["run_id"])["resources"]["optional_held"], ["lamp"])
        self.handles["lamp"].cancel.assert_not_called()

    def test_shared_reads_and_conflicting_writer(self):
        rt = self.runtime(actor("one", optional=("aim",)), actor("two", optional=("watch",)),
                          actor("exclusive", "camera"))
        one = rt.start("one")
        two = rt.start("two")
        self.assertEqual(rt.resources.snapshot()["c"], {one["run_id"]: "read", two["run_id"]: "read"})
        rt.start("exclusive")
        self.assertEqual(rt.get(one["run_id"])["resources"]["optional_held"], [])
        self.assertEqual(rt.get(two["run_id"])["resources"]["optional_held"], [])
        self.assertIsNotNone(rt.resources.free_period(MOTION))

    def test_blocked_or_invalid_request_leaves_optional_work_untouched(self):
        invalid = replace(
            FOREGROUND, lifecycle=Lifecycle(preconditions=(Condition("no_target", lambda h: False),))
        )
        rt = self.runtime(BACKGROUND, invalid, actor("busy", "lamp"), actor("both", "both"))
        rt.start("background")
        rt.start("busy")
        self.assertEqual(rt.start("foreground")["reason"], "no_target")
        self.assertEqual(rt.start("both")["reason"], "resource_busy")
        self.handles["move"].cancel.assert_not_called()

    def test_required_loan_and_optional_revocation_on_same_owner(self):
        rt = self.runtime(BACKGROUND, actor("other", "all"), loans=(Loan("background", "other"),))
        first = rt.start("background")
        other = rt.start("other")
        self.assertEqual(rt.get(first["run_id"])["phase"], "SUSPENDED")
        self.assertEqual(set(rt.resources.loans), {"a"})
        self.assertIn(("suspend", {"a"}), self.trace)
        self.assertEqual(self.trace.count(("stop", "move")), 1)
        rt.cancel(other["run_id"])
        self.assertEqual(rt.get(first["run_id"])["phase"], "RUNNING")
        self.assertIn(("resume", {"a"}), self.trace)
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["resources"]["optional_held"], ["move"])

    def test_suspended_lender_keeps_independent_optional_grant(self):
        rt = self.runtime(BACKGROUND, actor("other", "main"), FOREGROUND,
                          loans=(Loan("background", "other"),))
        rt.start("background")
        rt.start("other")
        owner = rt.by_name("background")
        self.assertTrue(owner.handler.ctx.has_optional("move"))
        fg = rt.start("foreground")
        self.assertFalse(owner.handler.ctx.has_optional("move"))
        rt.cancel(fg["run_id"])
        rt.tick()
        self.assertTrue(owner.handler.ctx.has_optional("move"))
        self.assertEqual(owner.phase, "SUSPENDED")

    def test_loan_failure_preserves_optional_operations(self):
        rt = self.runtime(BACKGROUND, actor("other", "all"), loans=(Loan("background", "other"),))
        rt.start("background")
        owner = rt.by_name("background")
        owner.handler.suspend = Mock(side_effect=RuntimeError("no"))
        self.assertEqual(rt.start("other")["reason"], "loan_failed")
        self.handles["move"].cancel.assert_not_called()
        self.assertEqual(owner.phase, "RUNNING")

    def test_interrupt_on_required_overlap_cancels_entire_owner(self):
        rt = self.runtime(BACKGROUND, actor("other", "all"), interrupts=(Interrupt("other", "background"),))
        first = rt.start("background")
        self.assertEqual(rt.start("other")["phase"], "ACQUIRING")
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["reason"], "interrupted")
        self.assertEqual(rt.by_name("other").phase, "RUNNING")
        self.assertEqual(self.trace.count(("stop", "move")), 1)

    def test_real_idle_yields_and_stale_event_cannot_displace_optional(self):
        rt = self.runtime(SCHEDULER, IDLE, BACKGROUND)
        self.now = 60
        rt.tick()
        idle = rt.by_name("idle_motion")
        self.assertIsNotNone(idle)
        bg = rt.start("background")
        self.assertFalse(bg["resources"]["optional_held"])
        rt.tick()
        self.assertEqual(rt.get(idle.id)["reason"], "interrupted")
        self.handles["idle_shift"].cancel.assert_called_once()
        self.assertEqual(rt.get(bg["run_id"])["resources"]["optional_held"], ["move"])
        self.assertIsNone(rt.resources.free_period(MOTION))
        rt.cancel(bg["run_id"])
        period = rt.resources.free_period(MOTION)
        self.assertEqual(period.previous, "background")
        self.assertEqual(period.generation, 2)
        stale = rt.spawn("idle_motion", {"generation": 0, "duration_s": 5}, "event")
        self.assertEqual(stale.receipt()["reason"], "stale_idle_period")
        self.now += 60
        rt.tick()
        self.assertIsNotNone(rt.by_name("idle_motion"))

    def test_one_shot_demand_beats_idle_event_on_same_tick(self):
        class Once(Actor):
            def poll(self):
                if self.ctx.clock() == 60:
                    self.ctx.try_start("move", {})

        rt = self.runtime(SCHEDULER, IDLE, replace(BACKGROUND, execution=replace(BACKGROUND.execution, handler=Once)))
        bg = rt.start("background")
        self.now = 60
        rt.tick()
        self.now += .05
        rt.tick()
        self.assertNotIn(("adapter", "idle_shift"), self.trace)
        self.assertEqual(rt.get(bg["run_id"])["resources"]["optional_held"], ["move"])
        self.assertEqual(self.trace.count(("adapter", "move")), 1)

    def test_idle_event_still_runs_when_same_tick_demand_is_blocked(self):
        rt = self.runtime(SCHEDULER, IDLE, actor("group", optional=("both",)), actor("busy", "lamp"))
        rt.start("busy")
        rt.start("group")
        self.now = 60
        rt.tick()
        self.assertIn(("adapter", "idle_shift"), self.trace)
        self.assertNotIn(("adapter", "both"), self.trace)
        idle = rt.by_name("idle_motion")
        self.assertEqual(idle.origin["source_run_id"], rt.by_name("scheduler").id)
        self.assertEqual(idle.event_path, ("scheduler", "idle_motion"))

    def test_idle_due_during_interruption_cannot_take_pending_motion(self):
        rt = self.runtime(SCHEDULER, IDLE, actor("led", "lamp"), actor("both", "both"),
                          interrupts=(Interrupt("both", "led"),))
        led = rt.start("led")
        self.now = 60
        both = rt.start("both")
        self.assertEqual(both["phase"], "ACQUIRING")
        rt.tick()
        self.assertNotIn(("adapter", "idle_shift"), self.trace)
        self.assertEqual(rt.get(led["run_id"])["reason"], "interrupted")
        self.assertEqual(rt.get(both["run_id"])["phase"], "RUNNING")
        rt.cancel(both["run_id"])
        rt.tick()
        self.assertIsNone(rt.by_name("idle_motion"))
        self.now += 60
        rt.tick()
        self.assertEqual(self.trace.count(("adapter", "idle_shift")), 1)

    def test_idle_opportunity_survives_a_foreground_timeout_without_republishing(self):
        waiting = actor("both", "both", resources=Resources(policy=ResourcePolicy(wait=True)))
        listener = actor(
            "listener",
            communication=Communication(listens=(on_event("idle_motion_due", source="scheduler"),)),
        )
        rt = self.runtime(SCHEDULER, IDLE, actor("led", "lamp"), waiting, listener)
        rt.start("listener")
        rt.start("led")
        self.now = 60
        both = rt.start("both")
        rt.tick()
        self.assertIsNone(rt.by_name("idle_motion"))
        self.now += 5
        rt.tick()
        self.assertEqual(rt.get(both["run_id"])["reason"], "acquisition_timeout")
        self.assertEqual(self.trace.count(("adapter", "idle_shift")), 1)
        scheduler = rt.by_name("scheduler")
        self.assertEqual(rt.get(scheduler.id)["events"].count("idle_motion_due"), 1)
        self.assertEqual(rt.by_name("idle_motion").origin["source_run_id"], scheduler.id)
        self.assertEqual(len(list(rt.by_name("listener").handler.ctx.observations())), 1)

    def test_cancelled_waiter_releases_motion_to_optional_demand_before_deferred_idle(self):
        waiting = actor("both", "both", resources=Resources(policy=ResourcePolicy(wait=True)))
        rt = self.runtime(SCHEDULER, IDLE, actor("led", "lamp"), waiting, BACKGROUND)
        rt.start("led")
        self.now = 60
        both = rt.start("both")
        bg = rt.start("background")
        self.assertFalse(bg["resources"]["optional_held"])
        rt.cancel(both["run_id"])
        rt.tick()
        self.assertEqual(rt.get(bg["run_id"])["resources"]["optional_held"], ["move"])
        self.assertNotIn(("adapter", "idle_shift"), self.trace)

    def test_unrelated_waiter_does_not_delay_idle(self):
        waiting = actor("waiting", "lamp", resources=Resources(policy=ResourcePolicy(wait=True)))
        rt = self.runtime(SCHEDULER, IDLE, actor("led", "lamp"), waiting)
        rt.start("led")
        self.now = 60
        self.assertEqual(rt.start("waiting")["phase"], "ACQUIRING")
        self.assertEqual(self.trace.count(("adapter", "idle_shift")), 1)

    def test_partial_availability_does_not_interrupt_idle(self):
        rt = self.runtime(SCHEDULER, IDLE, actor("group", optional=("both",)), actor("busy", "lamp"))
        rt.start("busy")
        self.now = 60
        rt.tick()
        rt.start("group")
        rt.tick()
        self.assertIsNone(rt.by_name("idle_motion").cancel_reason)

    def test_composition_requires_full_child_union_even_for_optional_call(self):
        child = replace(FOREGROUND, activation=Activation(triggers=(CHILD,)))
        rt = self.runtime(
            BACKGROUND,
            child,
            Behavior(
                name="parent",
                execution=Execution(composition=Call("foreground", on_failure="continue")),
            ),
        )
        bg = rt.start("background")
        parent = rt.start("parent")
        self.assertEqual(rt.get(bg["run_id"])["resources"]["optional_held"], [])
        self.assertEqual(rt.resources.snapshot()[MOTION], {parent["run_id"]: "write"})
        rt.cancel(parent["run_id"])
        rt.tick()
        self.assertFalse(rt.resources.delegations)
        self.assertEqual(rt.get(bg["run_id"])["resources"]["optional_held"], ["move"])

    def test_optional_only_during_handler_execution(self):
        child = replace(actor("child", "lamp"), activation=Activation(triggers=(CHILD,)))
        bg = replace(BACKGROUND, lifecycle=Lifecycle(setup=Call("child"), cleanup=Call("child")))
        rt = self.runtime(bg, child, FOREGROUND)
        first = rt.start("background")
        self.assertEqual(first["phase"], "PREPARING")
        self.assertFalse(first["resources"]["optional_held"])
        rt.by_name("child").handler.poll = lambda: {}
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["resources"]["optional_held"], ["move"])
        closing = rt.cancel(first["run_id"])
        self.assertEqual(closing["phase"], "FINALIZING")
        self.assertFalse(closing["resources"]["optional_held"])
        self.assertEqual(rt.start("foreground")["phase"], "RUNNING")
        rt.by_name("child").handler.poll = lambda: {}
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["status"], "CANCELLED")

    def test_late_start_failure_preserves_primary_and_does_not_spin(self):
        rt = self.runtime(BACKGROUND, FOREGROUND)
        blocker = rt.start("foreground")
        run = rt.start("background")
        rt.cancel(blocker["run_id"])
        self.device.start.side_effect = RuntimeError("no effect")
        rt.tick()
        rt.tick()
        live = rt.get(run["run_id"])
        self.assertEqual(live["phase"], "RUNNING")
        self.assertEqual(live["events"].count("optional_failed:move"), 1)
        self.assertIn("no effect", live["resources"]["optional_errors"]["move"])
        self.assertIsNotNone(rt.resources.free_period(MOTION))
        self.handles["main"].cancel.assert_not_called()
        self.device.start.side_effect = self.start_operation
        rt.by_name("background").handler.ctx.stop_optional("move")
        rt.tick()
        self.assertEqual(rt.get(run["run_id"])["resources"]["optional_held"], ["move"])

    def test_failed_stop_blocks_handoff_without_restarting_failed_owner(self):
        class Restarting(Actor):
            def resume(self, keys):
                super().resume(keys)
                self.operation = self.ctx.start("main", {})

        rt = self.runtime(replace(BACKGROUND, execution=replace(BACKGROUND.execution, handler=Restarting)), actor("other", "all"),
                          loans=(Loan("background", "other"),))
        first = rt.start("background")
        self.handles["move"].cancel.side_effect = [RuntimeError("cannot stop"), None]
        failed = rt.start("other")
        self.assertEqual(failed["reason"], "relinquish_failed")
        self.assertNotIn(("adapter", "all"), self.trace)
        self.assertFalse(rt.ready)
        self.assertFalse(rt.resources.loans)
        self.assertIn(("suspend", {"a"}), self.trace)
        self.assertNotIn(("resume", {"a"}), self.trace)
        self.assertEqual(self.trace.count(("adapter", "main")), 1)
        self.assertEqual(rt.resources.snapshot()[MOTION], {first["run_id"]: "write"})
        self.assertIn("background", rt.fault)
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["status"], "FAILED")
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_failed_stop_still_rolls_back_an_independent_lender(self):
        rt = self.runtime(actor("lender", "main"), actor("effect", optional=("move",)),
                          actor("other", "all"), loans=(Loan("lender", "other"),))
        lender = rt.start("lender")
        rt.start("effect")
        self.handles["move"].cancel.side_effect = [RuntimeError("cannot stop"), None]
        self.assertEqual(rt.start("other")["reason"], "relinquish_failed")
        self.assertIn(("resume", {"a"}), self.trace)
        self.assertEqual(rt.resources.snapshot()["a"], {lender["run_id"]: "write"})
        self.assertFalse(rt.resources.loans)
        self.assertNotIn(("adapter", "all"), self.trace)

    def test_failed_child_stop_blocks_loan_return_but_allows_nested_exit_work(self):
        class Reset(Actor):
            def poll(self):
                return {}

        child = actor("child", "main", activation=Activation(triggers=(CHILD,)))
        reset = replace(
            actor("reset", "lamp", activation=Activation(triggers=(CHILD,))),
            execution=Execution(handler=Reset, type="finite"),
        )
        exit_step = Behavior(
            name="restore",
            execution=Execution(composition=Call("reset")),
            activation=Activation(triggers=(CHILD,)),
        )
        restored = Condition("not_restored", lambda h: self.trace.count(("adapter", "lamp")) == 2)
        root = Behavior(
            name="root",
            execution=Execution(composition=Call("child")),
            lifecycle=Lifecycle(cleanup=Call("restore"), postconditions=(restored,), recovery=Call("restore")),
        )
        rt = self.runtime(actor("lender", "main"), root, child, exit_step, reset,
                          loans=(Loan("lender", "root"),))
        owner = rt.start("lender")
        borrower = rt.start("root")
        self.handles["main"].cancel.side_effect = RuntimeError("child stuck")
        failed = rt.cancel(borrower["run_id"])
        self.assertTrue(failed["recovered"])
        self.assertEqual(failed["status"], "FAILED")
        self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")
        self.assertNotIn(("resume", {"a"}), self.trace)
        self.assertFalse(rt.resources.loans)
        self.assertFalse(rt.resources.delegations)
        rt.tick()
        self.assertEqual(rt.get(owner["run_id"])["reason"], "controller_fault")
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_parallel_cleanup_drains_both_branches_after_optional_stop_failure(self):
        one = actor("one", "lamp", activation=Activation(triggers=(CHILD,)))
        two = actor("two", "camera", activation=Activation(triggers=(CHILD,)))
        root = replace(BACKGROUND, lifecycle=Lifecycle(cleanup=parallel(Call("one"), Call("two"))))
        rt = self.runtime(root, one, two)
        run = rt.start("background")
        self.handles["move"].cancel.side_effect = RuntimeError("stuck")
        closing = rt.cancel(run["run_id"])
        self.assertEqual(closing["phase"], "FINALIZING")
        self.assertEqual(rt.resources.unsafe_outputs, {MOTION})
        rt.by_name("one").handler.poll = lambda: {}
        rt.tick()
        self.assertIsNotNone(rt.by_name("two"))
        rt.by_name("two").handler.poll = lambda: {}
        rt.tick()
        failed = rt.get(run["run_id"])
        self.assertEqual(failed["reason"], "relinquish_failed")
        self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")
        self.assertEqual([rt.get(k)["status"] for k in failed["child_run_ids"]], ["SUCCESS", "SUCCESS"])
        self.assertFalse(rt.resources.delegations)
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_nested_parallel_recovery_skips_unsafe_output_and_finishes_safe_branch(self):
        child = actor("child", "both", activation=Activation(triggers=(CHILD,)))
        blocked = actor("blocked", "move", activation=Activation(triggers=(CHILD,)))
        safe = actor("safe", "main", activation=Activation(triggers=(CHILD,)))
        restore = Behavior(
            name="restore",
            execution=Execution(composition=parallel(Call("blocked"), Call("safe"))),
            activation=Activation(triggers=(CHILD,)),
        )
        root = Behavior(
            name="root",
            execution=Execution(composition=Call("child")),
            lifecycle=Lifecycle(
                recovery=Call("restore"), postconditions=(Condition("unknown", lambda h: False),)
            ),
        )
        rt = self.runtime(root, child, restore, blocked, safe)
        run = rt.start("root")
        self.handles["both"].cancel.side_effect = RuntimeError("child stuck")
        self.assertEqual(rt.cancel(run["run_id"])["phase"], "RECOVERING")
        self.assertNotIn(("adapter", "move"), self.trace)
        self.assertIn(("adapter", "main"), self.trace)
        rt.by_name("safe").handler.poll = lambda: {}
        rt.tick()
        self.assertEqual(rt.get(run["run_id"])["category"], "RECOVERY_FAILURE")
        self.assertEqual(rt.resources.unsafe_outputs, {MOTION, "b"})
        self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")
        self.assertFalse(rt.active)
        self.assertFalse(rt.resources.delegations)

    def test_failed_close_does_not_block_a_read_dependency_or_unused_reservations(self):
        reset = actor("reset", "camera", activation=Activation(triggers=(CHILD,)))
        root = actor("root", "aim", lifecycle=Lifecycle(cleanup=Call("reset")))
        rt = self.runtime(root, reset)
        run = rt.start("root")
        # Aiming reads c and writes motion. The reset child needs to write c.
        self.handles["aim"].cancel.side_effect = RuntimeError("stuck")
        self.assertEqual(rt.cancel(run["run_id"])["phase"], "FINALIZING")
        self.assertEqual(rt.resources.unsafe_outputs, {MOTION})
        self.assertIn(("adapter", "camera"), self.trace)
        rt.by_name("reset").handler.poll = lambda: {}
        rt.tick()
        self.assertEqual(rt.get(run["run_id"])["status"], "FAILED")
        self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")

    def test_faulted_parallel_cleanup_still_obeys_exit_deadline(self):
        one = actor("one", "lamp", activation=Activation(triggers=(CHILD,)))
        two = actor("two", "camera", activation=Activation(triggers=(CHILD,)))
        root = replace(
            BACKGROUND,
            lifecycle=Lifecycle(cleanup=parallel(Call("one"), Call("two"))),
            timeouts=replace(BACKGROUND.timeouts, cleanup_s=1),
        )
        rt = self.runtime(root, one, two)
        run = rt.start("background")
        self.handles["main"].cancel.side_effect = RuntimeError("stuck")
        rt.cancel(run["run_id"])
        self.now = 1
        rt.tick()
        self.assertEqual(rt.get(run["run_id"])["reason"], "cleanup_timeout")
        self.handles["lamp"].cancel.assert_called_once()
        self.handles["camera"].cancel.assert_called_once()
        self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")
        self.assertFalse(rt.active)
        self.assertFalse(rt.resources.delegations)

    def test_active_peer_cannot_issue_a_new_command_after_stop_failure(self):
        rt = self.runtime(actor("peer", "main"), FOREGROUND)
        peer = rt.start("peer")
        other = rt.start("foreground")
        self.handles["move"].cancel.side_effect = RuntimeError("stuck")
        rt.cancel(other["run_id"])
        handler = rt.by_name("peer").handler
        handler.poll = lambda: handler.ctx.start("main", {})
        rt.tick()
        self.assertEqual(rt.get(peer["run_id"])["reason"], "controller_fault")
        self.assertEqual(self.trace.count(("adapter", "main")), 1)

    def test_exit_stop_failure_drains_other_groups_and_requires_assistance(self):
        rt = self.runtime(actor("one", optional=("move", "lamp")))
        first = rt.start("one")
        self.handles["move"].cancel.side_effect = RuntimeError("stuck")
        failed = rt.cancel(first["run_id"])
        self.assertEqual(failed["reason"], "relinquish_failed")
        self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")
        self.handles["lamp"].cancel.assert_called_once()
        self.assertFalse(failed["resources"]["optional_held"])
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_failed_lender_cannot_resume_before_its_next_tick(self):
        rt = self.runtime(BACKGROUND, actor("other", "main"), FOREGROUND,
                          loans=(Loan("background", "other"),))
        bg = rt.start("background")
        borrowed = rt.start("other")
        self.handles["move"].cancel.side_effect = [RuntimeError("stuck"), None]
        self.assertEqual(rt.start("foreground")["reason"], "relinquish_failed")
        rt.cancel(borrowed["run_id"])
        self.assertNotIn(("resume", {"a"}), self.trace)
        rt.tick()
        self.assertEqual(rt.get(bg["run_id"])["status"], "FAILED")
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_timeout_and_shutdown_stop_optional_handles(self):
        rt = self.runtime(replace(BACKGROUND, timeouts=replace(BACKGROUND.timeouts, execution_s=2)))
        first = rt.start("background")
        self.now = 3
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["reason"], "execution_timeout")
        self.handles["move"].cancel.assert_called_once()
        rt.start("background")
        rt.close()
        self.handles["move"].cancel.assert_called_once()
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_unused_declaration_does_not_prevent_idle(self):
        rt = self.runtime(SCHEDULER, IDLE, replace(
            BACKGROUND,
            execution=replace(BACKGROUND.execution, handler=BehaviorHandler),
        ))
        self.assertFalse(rt.start("background")["resources"]["optional_held"])
        self.now = 60
        rt.tick()
        self.assertIsNotNone(rt.by_name("idle_motion"))
        self.assertNotIn("move", self.handles)

    def test_finishing_on_first_poll_cannot_interrupt_idle(self):
        class Once(Actor):
            def poll(self):
                self.ctx.try_start("move", {})
                return {}

        rt = self.runtime(
            SCHEDULER, IDLE, replace(BACKGROUND, execution=Execution(handler=Once, type="finite"))
        )
        self.now = 60
        rt.tick()
        idle = rt.by_name("idle_motion")
        self.assertEqual(rt.start("background")["status"], "SUCCESS")
        rt.tick()
        self.assertIs(idle, rt.by_name("idle_motion"))
        self.assertIsNone(idle.cancel_reason)
        self.assertNotIn("move", self.handles)

    def test_multi_key_conflict_notifies_once_and_waiter_never_takes_partial_group(self):
        rt = self.runtime(
            actor("background", optional=("both",)),
            actor("block", "main"),
            actor("wait", "all", resources=Resources(policy=ResourcePolicy(wait=True))),
            actor("both", "both"),
        )
        rt.start("background")
        rt.start("block")
        wait = rt.start("wait")
        self.assertEqual(wait["phase"], "ACQUIRING")
        rt.tick()
        self.handles["both"].cancel.assert_not_called()
        rt.cancel(wait["run_id"])
        original = self.handles["both"]
        rt.start("both")
        original.cancel.assert_called_once()
        self.assertEqual(self.trace.count(("stop", "both")), 1)

    def test_mixed_transfer_cannot_restart_a_prepared_output(self):
        rt = self.runtime(BACKGROUND, actor("other", "all"), loans=(Loan("background", "other"),))
        rt.start("background")
        owner = rt.by_name("background")
        # Even an adapter callback during cancellation cannot restart the lent output.
        def on_cancel():
            with self.assertRaisesRegex(BehaviorFailure, "transfer"):
                owner.handler.ctx.start("main", {})
            with self.assertRaisesRegex(BehaviorFailure, "transfer"):
                owner.handler.ctx.try_start("move", {})

        self.handles["move"].cancel.side_effect = on_cancel
        owner.handler.relinquish = Mock(side_effect=lambda name: owner.handler.ctx.start("main", {}))
        self.assertEqual(rt.start("other")["phase"], "RUNNING")
        owner.handler.relinquish.assert_not_called()
        self.assertEqual(self.trace.count(("adapter", "main")), 1)
        self.assertEqual(owner.phase, "SUSPENDED")

    def test_automatic_request_cannot_borrow_required_part_of_combined_handoff(self):
        other = actor("other", "all", activation=Activation(triggers=(on_event("alert"),)))
        rt = self.runtime(BACKGROUND, other, loans=(Loan("background", "other"),))
        first = rt.start("background")
        failed = rt.spawn("other", {}, "event").receipt()
        self.assertEqual(failed["reason"], "resource_busy")
        self.assertEqual(rt.get(first["run_id"])["resources"]["optional_held"], ["move"])
        self.handles["move"].cancel.assert_not_called()
        self.assertFalse(rt.resources.loans)

    def test_yielding_request_cannot_preempt_an_existing_optional_grant(self):
        yielding = replace(
            FOREGROUND,
            execution=replace(FOREGROUND.execution, type="finite"),
            resources=Resources(policy=ResourcePolicy(yield_to_optional=True)),
        )
        rt = self.runtime(BACKGROUND, yielding)
        first = rt.start("background")
        self.assertEqual(rt.start("foreground")["reason"], "resource_busy")
        self.assertEqual(rt.get(first["run_id"])["resources"]["optional_held"], ["move"])
        self.handles["move"].cancel.assert_not_called()

    def test_exits_cannot_depend_on_released_resources_even_through_nested_children(self):
        leaf = actor("leaf", "main", activation=Activation(triggers=(CHILD,)))
        tree = Behavior(
            name="tree",
            execution=Execution(composition=Call("leaf", on_failure="continue")),
            activation=Activation(triggers=(CHILD,)),
        )
        for optional in [(), ("move",)]:
            for phase in ("cleanup", "recovery"):
                owner = actor(
                    "owner",
                    "main",
                    lifecycle=Lifecycle(postconditions=(Condition("ok", lambda h: True),), **{phase: Call("tree")}),
                    optional=optional,
                )
                with self.subTest(optional=optional, phase=phase), self.assertRaisesRegex(ValueError, phase):
                    self.plan(owner, tree, leaf, actor("other", "main"), loans=(Loan("owner", "other"),))
                suspendable = replace(owner, lifecycle=replace(owner.lifecycle, suspendable=True))
                with self.subTest(optional=optional, phase=phase), self.assertRaisesRegex(ValueError, f"suspendable.*{phase}"):
                    self.plan(suspendable, tree, leaf)

    def test_no_return_callback_or_resurrection_during_unrelated_cleanup(self):
        child = actor("child", "lamp", activation=Activation(triggers=(CHILD,)))
        bg = replace(BACKGROUND, lifecycle=Lifecycle(cleanup=Call("child")))
        rt = self.runtime(bg, child, actor("other", "main"), loans=(Loan("background", "other"),))
        first = rt.start("background")
        other = rt.start("other")
        self.assertEqual(rt.cancel(first["run_id"])["phase"], "FINALIZING")
        rt.cancel(other["run_id"])
        self.assertNotIn(("resume", {"a"}), self.trace)
        self.assertFalse(rt.resources.loans)
        self.assertIsNotNone(rt.resources.free_period("a"))
        rt.by_name("child").handler.poll = lambda: {}
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["status"], "CANCELLED")
        self.assertEqual(rt.resources.free_period("a").generation, 1)

    def test_interruption_finishes_before_optional_arbitration(self):
        rt = self.runtime(actor("block", "move"), BACKGROUND, FOREGROUND,
                          interrupts=(Interrupt("foreground", "block"),))
        rt.start("block")
        bg = rt.start("background")
        self.assertEqual(rt.start("foreground")["phase"], "ACQUIRING")
        rt.tick()
        self.assertEqual(rt.by_name("foreground").phase, "RUNNING")
        self.assertNotIn("acquired:move", rt.get(bg["run_id"])["events"])
        self.assertEqual(self.trace.count(("adapter", "move")), 2)

    def test_primary_completion_and_unblock_on_same_tick(self):
        class CheckPrimary(Actor):
            def poll(self):
                if self.ctx.finished(self.operation):
                    return {}
                super().poll()

        rt = self.runtime(FOREGROUND, replace(
            BACKGROUND,
            execution=replace(BACKGROUND.execution, handler=CheckPrimary),
        ))
        block = rt.start("foreground")
        first = rt.start("background")
        self.handles["main"].poll.return_value = {"status": "completed"}
        rt.cancel(block["run_id"])
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["status"], "SUCCESS")
        self.assertEqual(self.trace.count(("adapter", "move")), 1)

    def test_pending_interrupt_protects_other_free_keys_in_the_same_request(self):
        rt = self.runtime(BACKGROUND, FOREGROUND, actor("led", "lamp"), actor("both", "both"),
                          interrupts=(Interrupt("both", "led"),))
        motion = rt.start("foreground")
        rt.start("led")
        bg = rt.start("background")
        rt.cancel(motion["run_id"])
        # Motion has just become free. The foreground request is still waiting
        # for the LED owner's cancellation to be processed.
        self.assertEqual(rt.start("both")["phase"], "ACQUIRING")
        rt.tick()
        self.assertEqual(rt.by_name("both").phase, "RUNNING")
        self.assertNotIn("acquired:move", rt.get(bg["run_id"])["events"])

    def test_delegated_request_runs_before_optional_dispatch(self):
        class Service(BehaviorHandler):
            def ready(self):
                return True

        service = launch_service(
            name="service",
            handler=Service,
            timeouts=Timeouts(ready_s=1),
        )
        rt = self.runtime(service, BACKGROUND, FOREGROUND, delegations=[("service", "foreground")])
        block = rt.start("foreground")
        bg = rt.start("background")
        rt.cancel(block["run_id"])
        ticket = rt.by_name("service").handler.ctx.request("foreground", {}, "alert")
        rt.tick()
        self.assertEqual(ticket.receipt()["phase"], "RUNNING")
        self.assertNotIn("acquired:move", rt.get(bg["run_id"])["events"])

    def test_no_start_from_suspend_callback_and_rollback_can_resume(self):
        rt = self.runtime(BACKGROUND, actor("other", "all"), loans=(Loan("background", "other"),))
        rt.start("background")
        owner = rt.by_name("background")

        def suspend(keys):
            owner.handler.close()
            owner.handler.ctx.start("main", {})

        def resume(keys):
            owner.handler.operation = owner.handler.ctx.start("main", {})

        owner.handler.suspend = suspend
        owner.handler.resume = resume
        rejected = rt.start("other")
        self.assertEqual(rejected["reason"], "loan_failed")
        self.assertIn("resource_transfer", rejected["detail"])
        self.assertEqual(owner.phase, "RUNNING")
        self.assertIs(owner.handler.operation, self.handles["main"])
        self.handles["move"].cancel.assert_not_called()
        self.assertTrue(rt.ready)

    def test_same_pass_explicit_or_event_request_beats_new_demand(self):
        alert = replace(FOREGROUND, activation=Activation(triggers=(EXPLICIT, on_event("alert"))))
        rt = self.runtime(
            replace(BACKGROUND, communication=Communication(emits={"alert": {"type": "object"}})), alert
        )
        block = rt.start("foreground")
        bg = rt.start("background")
        rt.cancel(block["run_id"])
        explicit = rt.start("foreground")
        rt.cancel(explicit["run_id"])
        rt.by_name("background").handler.ctx.emit("alert")
        rt.tick()
        self.assertNotIn("acquired:move", rt.get(bg["run_id"])["events"])
        self.assertEqual(rt.by_name("foreground").trigger, "event")

    def test_demand_expires_and_stop_cancels_both_queued_and_active_work(self):
        rt = self.runtime(BACKGROUND, FOREGROUND)
        block = rt.start("foreground")
        rt.start("background")
        owner = rt.by_name("background")
        ctx = owner.handler.ctx
        owner.handler.poll = lambda: None
        rt.cancel(block["run_id"])
        rt.tick()
        self.assertFalse(ctx.has_optional("move"))
        ctx.try_start("move", {})
        ctx.stop_optional("move")
        rt.tick()
        self.assertFalse(ctx.has_optional("move"))
        data = {"value": [1]}
        self.assertIsNone(ctx.try_start("move", data))
        data["value"].append(2)
        rt.tick()
        self.device.start.assert_called_with("move", {"value": [1]})
        ctx.stop_optional("move")
        ctx.stop_optional("move")
        self.handles["move"].cancel.assert_called_once()
        self.assertIsNotNone(rt.resources.free_period(MOTION))

    def test_completed_handle_releases_even_without_new_demand(self):
        rt = self.runtime(BACKGROUND)
        first = rt.start("background")
        rt.by_name("background").handler.poll = lambda: None
        self.handles["move"].poll.return_value = {"status": "completed"}
        rt.tick()
        self.assertFalse(rt.get(first["run_id"])["resources"]["optional_held"])
        self.assertIsNotNone(rt.resources.free_period(MOTION))
        self.handles["move"].cancel.assert_not_called()

    def test_poll_failure_stops_only_failed_effect(self):
        rt = self.runtime(BACKGROUND)
        first = rt.start("background")
        self.handles["move"].poll.side_effect = RuntimeError("effect lost")
        rt.tick()
        live = rt.get(first["run_id"])
        self.assertIn("effect lost", live["resources"]["optional_errors"]["move"])
        self.assertFalse(live["resources"]["optional_held"])
        self.handles["move"].cancel.assert_called_once()
        self.handles["main"].cancel.assert_not_called()
        self.assertTrue(rt.ready)

    def test_poll_failure_with_unconfirmed_stop_faults_controller(self):
        rt = self.runtime(BACKGROUND)
        first = rt.start("background")
        self.handles["move"].poll.side_effect = RuntimeError("effect lost")
        self.handles["move"].cancel.side_effect = RuntimeError("stuck")
        rt.tick()
        self.assertEqual(rt.get(first["run_id"])["reason"], "relinquish_failed")
        self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")
