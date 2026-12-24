"""Run the public contract with a fictional catalog, provider and YAML profile."""

import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from time import monotonic, sleep

from behavior_controllers.deployment import plan_from_profile
from behavior_controllers.profiles import Profile, profile
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.handler import BehaviorHandler, Lender
from behavior_controllers.scheduling.sleep import SleepWindow
from behavior_controllers.schema.behavior import Concurrency, Execution, Lifecycle, Timeouts, launch_service
from behavior_controllers.schema.composition import Call, Condition
from behavior_controllers.schema.dependencies import Dependencies, ready
from behavior_controllers.schema.resources import ResourcePolicy, Resources

from clockwork import CATALOG, PROFILE, plan
from clockwork.robot import Clockwork
from template import SPEC
from template.handler import Template


class ClockworkTests(unittest.TestCase):
    def setUp(self):
        self.robot = Clockwork()
        self.now = 0.0

    def runtime(self, **overrides):
        deployment = profile(PROFILE)
        resolved, factory = plan_from_profile(deployment, [self.robot], catalog={**CATALOG, **overrides})
        self.assertIsNone(factory)
        rt = Runtime(resolved, clock=lambda: self.now)
        rt.__enter__()
        self.addCleanup(rt.close)
        return rt

    def test_no_shipped_behavior_imports_or_files_required(self):
        # A separate interpreter catches imports hidden by other test modules.
        code = """
import sys
sys.path.insert(0, "tests")
from clockwork.__main__ import main
main()
assert 'behavior_controllers.behaviors' not in sys.modules
assert 'behavior_controllers.scheduling.reminders' not in sys.modules
"""
        output = subprocess.check_output([sys.executable, "-c", code], text=True, cwd=Path(__file__).parents[1])
        self.assertIn("suspended -> lent", output)
        self.assertIn("terminated -> interrupted", output)

    def test_production_names_have_no_special_meaning(self):
        # Neither of these commands should affect the running drive or need a rest provider.
        specs = {name: replace(CATALOG["flash"], name=name) for name in ("rest", "scheduler")}
        specs["wind"] = SPEC
        deployment = Profile("clockwork", tuple(specs))
        resolved, _ = plan_from_profile(deployment, [self.robot], catalog=specs)
        self.assertIsNone(resolved.rest_controller)
        with Runtime(resolved) as rt:
            wind = rt.start("wind")
            for name in ("rest", "scheduler"):
                self.assertEqual(rt.start(name)["status"], "SUCCESS")
                self.assertEqual(rt.get(wind["run_id"])["phase"], "RUNNING")

    def test_loan_returns_on_success_and_retains_progress(self):
        rt = self.runtime()
        wind = rt.start("wind")["run_id"]
        handler = rt.by_name("wind").handler
        first = self.robot.outputs["key"]
        other = rt.start("detour")["run_id"]
        self.assertEqual(rt.get(wind)["phase"], "SUSPENDED")
        self.assertEqual(first.poll()["status"], "cancelled")
        self.assertEqual(handler.ctx.lent_resources, {"key"})
        saved = handler.progress
        rt.tick()
        self.assertEqual(handler.progress, saved)
        rt.tick()
        self.assertEqual(rt.get(other)["result"], {"ticks": 3})
        self.assertFalse(handler.ctx.lent_resources)
        self.assertEqual(rt.get(wind)["phase"], "RUNNING")
        rt.tick()
        self.assertEqual(handler.progress, saved + 1)
        self.assertIsNot(self.robot.outputs["key"], first)
        self.assertEqual(rt.cancel(wind)["status"], "CANCELLED")
        self.assertFalse(self.robot.outputs)

    def test_template_reopens_stopped_drive_after_rollback(self):
        class Refuse(Template):
            def suspend(self, resources):
                self.checkpoint = self.progress
                super().suspend(resources)
                raise RuntimeError("cannot finish handoff")

        rt = self.runtime(wind=replace(SPEC, execution=replace(SPEC.execution, handler=Refuse)))
        wind = rt.start("wind")["run_id"]
        handler = rt.by_name("wind").handler
        first = self.robot.outputs["key"]
        self.assertEqual(rt.start("detour")["reason"], "loan_failed")
        self.assertEqual(first.poll()["status"], "cancelled")
        self.assertFalse(handler.ctx.lent_resources)
        self.assertEqual(rt.get(wind)["phase"], "RUNNING")
        rt.tick()
        self.assertIsNot(self.robot.outputs["key"], first)
        self.assertEqual(handler.progress, handler.checkpoint + 1)

    def test_interrupted_run_never_resumes(self):
        rt = self.runtime()
        wind = rt.start("wind")["run_id"]
        halt = rt.start("halt")
        self.assertEqual(halt["phase"], "ACQUIRING")
        rt.tick()
        self.assertEqual(rt.get(halt["run_id"])["status"], "SUCCESS")
        self.assertEqual(rt.get(wind)["reason"], "interrupted")
        self.assertEqual(rt.get(wind)["status"], "CANCELLED")
        self.assertNotIn("returned", rt.get(wind)["events"])
        self.assertFalse(self.robot.outputs)

    def test_optional_effect_preempted_and_requested_again(self):
        rt = self.runtime()
        wind = rt.start("wind")["run_id"]
        key = self.robot.outputs["key"]
        bulb = self.robot.outputs["bulb"]
        self.assertEqual(rt.start("flash")["status"], "SUCCESS")
        self.assertNotIn("bulb", self.robot.outputs)
        self.assertEqual(rt.get(wind)["phase"], "RUNNING")
        rt.tick()
        self.assertIs(self.robot.outputs["key"], key)
        self.assertIsNot(self.robot.outputs["bulb"], bulb)

    def test_launch_event_listener_child_and_delegation(self):
        rt = self.runtime()
        service = rt.ready_producer("timekeeper")
        self.assertEqual(service.output, 0)
        ticket = service.ctx.request("signal", {}, "ping")
        rt.tick()
        self.assertEqual(ticket.receipt()["trigger"], "delegated")
        rt.tick()
        rt.tick()
        # A delegated event cannot loop back into the requesting service.
        self.assertEqual(service.output, 0)
        echo, = [r for r in rt.history.values() if r["name"] == "echo"]
        self.assertEqual(echo["trigger"], "event")
        self.assertEqual(echo["source_run_id"], ticket.receipt()["run_id"])
        rt.start("signal")
        rt.tick()
        rt.tick()
        self.assertEqual(service.output, 1)
        parent = rt.start("announce")
        self.assertEqual(parent["result"], {"rang": True})
        self.assertEqual(len(parent["child_run_ids"]), 2)
        for child in parent["child_run_ids"]:
            self.assertEqual(rt.get(child)["parent_run_id"], parent["run_id"])
            self.assertEqual(rt.get(child)["trigger"], "child")
        for name in ("bell", "echo", "display"):
            with self.assertRaises(ValueError):
                rt.start(name)
        with self.assertRaises(ValueError):
            rt.cancel(rt.by_name("timekeeper").id)

    def test_user_privileges_and_independent_cancellation(self):
        rt = self.runtime()
        wind = rt.start("wind")["run_id"]
        ctx = rt.ready_producer("timekeeper").ctx
        with self.assertRaises(ValueError):
            ctx.request("flash", {}, "denied")
        for action in ("detour", "halt"):
            automatic = ctx.request(action, {}, action)
            rt.tick()
            self.assertEqual(automatic.receipt()["reason"], "resource_busy")
        ticket = ctx.request("detour", {}, "manual", authority="explicit")
        rt.tick()
        self.assertEqual(rt.get(wind)["phase"], "SUSPENDED")
        ctx.cancel_run(ticket.receipt()["run_id"])
        self.assertEqual(rt.get(wind)["phase"], "RUNNING")
        with self.assertRaises(ValueError):
            ctx.cancel_run(rt.by_name("display").id)
        for name in ("wind", "display"):
            with self.assertRaises(ValueError):
                rt.by_name(name).handler.ctx.cancel_run(wind)

    def test_duplicate_identity_and_validation_before_acquisition(self):
        rt = self.runtime()
        run = rt.start("wind")
        self.assertEqual(rt.start("wind", {"ticks": 0})["run_id"], run["run_id"])
        self.assertEqual(rt.start("wind", {"ticks": 1})["reason"], "already_running")
        invalid = rt.start("wind", {"ticks": -1})
        self.assertEqual(invalid["category"], "VALIDATION_FAILURE")
        self.assertNotIn("finalizing", invalid["events"])
        self.assertEqual(rt.get(run["run_id"])["phase"], "RUNNING")

    def test_interruption_disables_reuse_before_cleanup(self):
        rt = self.runtime()
        wind = rt.start("wind")["run_id"]
        ctx = rt.ready_producer("timekeeper").ctx
        halt = ctx.request("halt", {}, "stop", authority="explicit")
        retry = rt.start("wind")  # Dispatches halt before admitting the new request.
        self.assertEqual(halt.receipt()["phase"], "ACQUIRING")
        self.assertNotEqual(retry["run_id"], wind)
        self.assertEqual(retry["reason"], "already_running")
        self.assertNotIn("reuse", rt.get(wind)["events"])
        rt.tick()
        self.assertEqual(rt.get(wind)["status"], "CANCELLED")
        self.assertEqual(rt.get(wind)["reason"], "interrupted")
        self.assertEqual(halt.receipt()["status"], "SUCCESS")
        self.assertEqual(rt.start("wind")["phase"], "RUNNING")

    def test_suspended_lender_is_still_reusable(self):
        rt = self.runtime()
        wind = rt.start("wind")["run_id"]
        rt.start("detour")
        retry = rt.start("wind")
        self.assertEqual(retry["phase"], "SUSPENDED")
        self.assertEqual(retry["run_id"], wind)

    def test_queue_and_replace(self):
        rt = self.runtime(
            wind=replace(SPEC, concurrency=Concurrency(policy="queue")),
            detour=replace(CATALOG["detour"], concurrency=Concurrency(policy="replace")),
        )
        first = rt.start("wind")
        waiting = rt.start("wind")
        self.assertEqual(waiting["phase"], "ACQUIRING")
        rt.cancel(first["run_id"])
        rt.tick()
        self.assertEqual(rt.get(waiting["run_id"])["phase"], "RUNNING")
        old = rt.start("detour")
        new = rt.start("detour")
        rt.tick()
        self.assertEqual(rt.get(old["run_id"])["reason"], "replaced")
        self.assertEqual(rt.get(new["run_id"])["phase"], "RUNNING")

    def test_acquisition_and_execution_deadlines(self):
        rt = self.runtime(wind=replace(SPEC, resources=Resources(policy=ResourcePolicy(wait=True))),
                          detour=replace(CATALOG["detour"], timeouts=Timeouts(execution_s=4)))
        detour = rt.start("detour", {"ticks": 10})
        waiting = rt.start("wind")
        self.now = 2
        rt.tick()
        self.assertEqual(rt.get(waiting["run_id"])["reason"], "acquisition_timeout")
        self.now = 4
        rt.tick()
        self.assertEqual(rt.get(detour["run_id"])["reason"], "execution_timeout")
        self.assertFalse(self.robot.outputs)

    def test_late_rejection_still_closes_without_start(self):
        calls = []

        class Traced(Template):
            def start(self):
                calls.append("start")
                super().start()

            def close(self):
                calls.append("close")
                super().close()

        check = Condition("blocked", lambda h: False, check_at=("before_execution",))
        rt = self.runtime(wind=replace(SPEC, execution=Execution(handler=Traced),
                                       lifecycle=Lifecycle(preconditions=(check,))))
        self.assertEqual(rt.start("wind")["reason"], "blocked")
        self.assertEqual(calls, ["close"])
        self.assertFalse(any(rt.resources.snapshot().values()))

    def test_setup_cleanup_and_verified_recovery(self):
        checks = []

        def verify(handler):
            checks.append(handler.operation)
            return len(checks) == 2

        steps = replace(SPEC.lifecycle, setup=Call("bell"), cleanup=Call("bell"), recovery=Call("bell"),
                        postconditions=(Condition("verify_again", verify, on=("success",)),))
        rt = self.runtime(wind=replace(SPEC, lifecycle=steps))
        run = rt.start("wind", {"ticks": 1})
        self.assertEqual(len(run["child_run_ids"]), 3)
        self.assertEqual(checks, [None, None])
        self.assertTrue(run["recovered"])
        self.assertEqual(run["status"], "FAILED")
        self.assertEqual(rt.health, "DEGRADED")
        self.assertFalse(self.robot.outputs)

    def test_invariant_failure_during_loan_leaves_borrower_running(self):
        valid = True
        rule = Lifecycle(invariants=(Condition("lost", lambda h: valid),))
        rt = self.runtime(wind=replace(SPEC, lifecycle=rule))
        wind = rt.start("wind")["run_id"]
        other = rt.start("detour")["run_id"]
        valid = False
        rt.tick()
        self.assertEqual(rt.get(wind)["category"], "INVARIANT_FAILURE")
        self.assertEqual(rt.get(other)["phase"], "RUNNING")
        self.assertIn("key", self.robot.outputs)
        rt.tick()
        self.assertEqual(rt.get(other)["status"], "SUCCESS")
        self.assertFalse(self.robot.outputs)

    def test_device_pause_is_distinct_from_lending(self):
        rt = self.runtime()
        display = rt.ready_producer("display")
        wind = rt.start("wind")
        quiet = rt.start("power_down")

        def until(mode):
            deadline = monotonic() + 3
            while rt.rest.mode != mode:
                self.assertLess(monotonic(), deadline, rt.fault)
                rt.tick()
                sleep(.001)

        until("asleep")
        self.assertFalse(rt.can_trigger_actions)
        self.assertEqual(rt.ready_producer("timekeeper").ctx.get_run(quiet["run_id"])["status"], "RUNNING")
        self.assertTrue(self.robot.asleep)
        self.assertEqual(rt.get(wind["run_id"])["reason"], "interrupted")
        self.assertIsNone(display.output)
        self.assertTrue(rt.ready_producer("timekeeper").ready())
        self.assertEqual(rt.start("flash")["reason"], "robot_resting")
        rt.cancel(quiet["run_id"])
        until("awake")
        self.assertTrue(rt.can_trigger_actions)
        self.assertFalse(self.robot.asleep)
        self.assertIs(rt.ready_producer("display"), display)
        self.assertTrue(display.ready())

    def test_delegations_are_checked_at_submission_and_dispatch(self):
        rt = self.runtime()
        ctx = rt.ready_producer("timekeeper").ctx
        self.assertTrue(ctx.can_trigger_actions)
        # Admit rest between submission and the next dispatch pass.
        queued = ctx.request("signal", {}, "queued")
        rt.spawn("power_down", {}, "explicit")
        self.assertTrue(ctx.accepting_requests)
        self.assertFalse(ctx.can_trigger_actions)
        rt.tick()
        self.assertEqual(queued.receipt(), {"status": "FAILED", "detail": "robot_resting"})
        for requested in (False, True):
            rejected = ctx.request("signal", {}, "early", authority="explicit" if requested else "automatic")
            self.assertEqual(rejected.receipt(), {"status": "FAILED", "detail": "robot_resting"})
        self.assertFalse(rt.requests.pending)
        self.assertFalse(any(row["name"] == "signal" for row in rt.history.values()))

    def test_wake_waits_for_declared_producers_and_blocks_early_event_starts(self):
        class Signal(BehaviorHandler):
            available = True

            def ready(self):
                return self.available

        signal = launch_service(
            name="signal", handler=Signal, timeouts=Timeouts(ready_s=5),
            communication=replace(CATALOG["signal"].communication, provides="counter.v1"),
        )
        display = replace(CATALOG["display"], dependencies=Dependencies(services=(ready("signal", "counter.v1"),)))
        deployment = replace(profile(PROFILE), delegations=())
        catalog = {**CATALOG, "signal": signal, "display": display}
        resolved, _ = plan_from_profile(deployment, [self.robot], catalog=catalog)
        rt = Runtime(resolved, clock=lambda: self.now)
        rt.__enter__()
        self.addCleanup(rt.close)
        producer = rt.by_name("signal")
        consumer = rt.by_name("display")

        def wait_until(condition):
            limit = monotonic() + 3
            while not condition():
                self.assertIsNone(rt.fault)
                self.assertLess(monotonic(), limit)
                rt.tick()
                sleep(.001)

        rt.start("power_down")
        wait_until(lambda: rt.rest.mode == "asleep")
        producer.handler.available = False
        rt.rest.wake()
        wait_until(lambda: not producer.paused)
        # The display's one-second readiness budget starts only when it can start.
        self.now += 2
        producer.handler.ctx.emit("ding")
        rt.tick()
        self.assertTrue(consumer.paused)
        self.assertEqual(rt.rest.mode, "waking")
        # Publish again on the very tick that will release the rest run.
        # Continuing listeners can observe it, but it cannot launch echo.
        producer.handler.available = True
        producer.handler.ctx.emit("ding")
        wait_until(lambda: rt.rest.mode == "awake")
        rt.tick()
        self.assertEqual(rt.ready_producer("timekeeper").output, 2)
        self.assertFalse(consumer.paused)
        self.assertFalse(any(row["name"] == "echo" for row in rt.history.values()))
        producer.handler.ctx.emit("ding")
        rt.tick()
        self.assertEqual(list(rt.history.values())[-1]["name"], "echo")

    def test_only_pausable_launch_compositions_conflict_with_rest(self):
        display = replace(CATALOG["display"], execution=Execution(type="ongoing", composition=Call("bell")))
        catalog = {**CATALOG, "display": display}
        deployment = profile(PROFILE)
        with self.assertRaisesRegex(ValueError, "display.*composition.*rest"):
            plan_from_profile(deployment, [self.robot], catalog=catalog)
        # The same composition is legal without a rest controller or if it stays active.
        awake = replace(deployment, names=tuple(n for n in deployment.names if n != "power_down"))
        plan_from_profile(awake, [self.robot], catalog=catalog)
        catalog["display"] = replace(display, execution=replace(display.execution, continue_during_rest=True))
        plan_from_profile(deployment, [self.robot], catalog=catalog)

    def test_role_validation_uses_declarations(self):
        deployment = replace(profile(PROFILE), sleep=SleepWindow(enabled=True))
        plan_from_profile(deployment, [self.robot], catalog=CATALOG)
        plain = replace(CATALOG["power_down"], execution=Execution(handler=BehaviorHandler))
        with self.assertRaisesRegex(ValueError, "Scheduled sleep"):
            plan_from_profile(deployment, [self.robot], catalog={**CATALOG, "power_down": plain})
        with self.assertRaisesRegex(ValueError, "Only launch services"):
            plan_from_profile(deployment, [self.robot], catalog={**CATALOG, "power_down": replace(
                plain, execution=Execution(handler=BehaviorHandler, continue_during_rest=True))})

    def test_lender_opt_in_and_invalid_hook_signatures(self):
        class Wrong(Template):
            def resume(self):
                pass

        class Async(Template):
            async def poll(self):
                pass

        self.assertTrue(issubclass(Template, Lender))
        self.assertFalse(issubclass(BehaviorHandler, Lender))
        for handler, error in ((BehaviorHandler, "must implement suspend"), (Wrong, "resume"), (Async, "poll")):
            with self.subTest(handler=handler), self.assertRaisesRegex(ValueError, error):
                self.runtime(wind=replace(SPEC, execution=Execution(handler=handler)))

    def test_shutdown_closes_all_handles(self):
        with Runtime(plan(self.robot)) as rt:
            rt.start("wind")
            rt.start("detour")
        self.assertFalse(rt.active)
        self.assertFalse(self.robot.outputs)
