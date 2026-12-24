"""Drive one invocation through admission, work, cleanup and bounded recovery."""

from concurrent.futures import Future

from behavior_adapter.schemas.validation import validate_payload

from ..schema.lifecycle import BehaviorFailure, Health, Outcome, Phase
from ..schema.lifecycle import FailureCategory as Category
from .composition import execute, stop_children


def check(conditions, handler):
    for condition in conditions:
        if not condition.test(handler):
            raise BehaviorFailure(condition.reason)


def check_preconditions(run, checkpoint):
    checks = [c for c in run.spec.lifecycle.preconditions if checkpoint in c.checkpoints]
    if checks and checkpoint == "before_execution":
        run.handler.refresh()
    check(checks, run.handler)


def acquire(run):
    runtime = run.runtime
    run.transition(Phase.ACQUIRING)
    run.category = Category.RESOURCE
    # A request may have waited for admission or for another owner to settle.
    waiting = False
    while True:
        if waiting:
            runtime.check_action_state(run)
        waiting = True
        if runtime.fault and not run.parent:
            raise BehaviorFailure("controller_fault", runtime.fault, category=Category.DEPENDENCY)
        if runtime.clock() - run.started_at >= run.spec.timeouts.acquisition_s:
            raise BehaviorFailure("acquisition_timeout", category=Category.TIMEOUT)
        if not runtime.admit(run):
            yield
            continue
        try:
            runtime.resources.acquire(run)
            run.acquired = True
            return
        except BehaviorFailure as exc:
            if exc.reason in ("interrupt_pending", "loan_pending") or (
                exc.reason == "resource_busy" and run.spec.resources.policy.wait
            ):
                yield
            else:
                raise


def suspend(run):
    """Keep the handler live but give up the root's entire reservation."""
    resources = run.runtime.resources
    if not run.spec.lifecycle.suspendable or resources.transferring or not run.live:
        raise BehaviorFailure("invalid_suspension", category=Category.RESOURCE)
    if run.suspension_reason == "voluntary":
        return
    if run.phase != Phase.RUNNING or run.parent or run.children or resources.is_preparing_loan(run):
        raise BehaviorFailure("invalid_suspension", category=Category.RESOURCE)
    try:
        run.handler.stop_operation()
    except Exception as exc:
        raise BehaviorFailure("relinquish_failed", str(exc), category=Category.CLEANUP) from exc
    resources.end_optional(run)
    resources.release(run)
    run.acquired = False
    run.started_writes.clear()
    run.transition(Phase.SUSPENDED)


def resume(run):
    """Try once under normal arbitration. No new admission, setup or handler."""
    resources = run.runtime.resources
    if (not run.spec.lifecycle.suspendable or resources.transferring
            or not run.live or run.suspension_reason != "voluntary"):
        raise BehaviorFailure("invalid_resume", category=Category.RESOURCE)
    if run.runtime.fault:
        raise BehaviorFailure("controller_fault", run.runtime.fault, category=Category.DEPENDENCY)
    try:
        resources.acquire(run)
    except BehaviorFailure as exc:
        if exc.category is None:
            exc.category = Category.RESOURCE
        raise
    run.acquired = True
    run.transition(Phase.RUNNING)


def work(run):
    yield from acquire(run)
    spec = run.spec
    run.transition(Phase.PREPARING)
    run.category = Category.PRECONDITION
    yield from run.runtime.rest.before_setup(run)
    yield from execute(run, spec.lifecycle.setup)
    check_preconditions(run, "before_execution")
    run.runtime.rest.before_execution(run)
    run.transition(Phase.RUNNING)
    run.category = Category.INVARIANT
    check(spec.lifecycle.invariants, run.handler)
    run.category = Category.EXECUTION
    if spec.execution.composition is not None:
        run.announce()
        result = yield from execute(run, spec.execution.composition)
    else:
        while run.paused:
            yield
        run.handler.start()
        run.handler_started = True
        if not run.entry.resources.optional or run.entry.resources.required_writes():
            run.announce()
        while True:
            if run.optional_handles:
                run.runtime.resources.poll_optional(run)
            result = run.handler.poll()
            if result is not None:
                break
            if spec.execution.type == "immediate":
                raise BehaviorFailure("immediate_result_missing")
            yield
    run.category = Category.INVARIANT
    check(spec.lifecycle.invariants, run.handler)
    run.category = Category.POSTCONDITION
    return validate_payload(spec.interface.result, result)


def guard(run):
    if run.spec.timeouts.execution_s is not None and run.runtime.clock() - run.started_at >= run.spec.timeouts.execution_s:
        raise BehaviorFailure("execution_timeout", category=Category.TIMEOUT)
    for name in run.entry.services:
        run.runtime.ready_producer(name)
    if run.phase in (Phase.RUNNING, Phase.SUSPENDED):
        run.category = Category.INVARIANT
        check(run.spec.lifecycle.invariants, run.handler)
        run.category = Category.EXECUTION


def finish(run):
    """Filter acquired exits after cleanup. Recovery must recheck the original obligations."""
    spec = run.spec
    run.transition(Phase.FINALIZING)
    run.exit_deadline = run.runtime.clock() + spec.timeouts.cleanup_s
    failures = yield from stop_children(run.children)
    if failures:
        run.fail(BehaviorFailure("child_cleanup_failed", cause=failures[0]), Category.CLEANUP)
    try:
        run.runtime.resources.end_optional(run)
    except BehaviorFailure as exc:
        run.fail(exc, Category.CLEANUP)
        run.runtime.fault_run(run, Health.ASSISTANCE_REQUIRED)
    try:
        if run.handler_started:
            while not run.handler.ready_to_close():
                yield
    except Exception as exc:  # noqa: BLE001 - still attempt close after an unconfirmed stop
        run.runtime.resources.unsafe_outputs.update(run.started_writes)
        run.fail(exc, Category.CLEANUP)
        run.runtime.fault_run(run, Health.ASSISTANCE_REQUIRED)
    try:
        pending = run.close_handler()
        if isinstance(pending, Future):
            while not pending.done():
                yield
            pending.result()
    except Exception as exc:  # noqa: BLE001 - continue with declared cleanup after driver errors
        run.runtime.resources.unsafe_outputs.update(run.started_writes)
        run.fail(exc, Category.CLEANUP)
        run.runtime.fault_run(run, Health.ASSISTANCE_REQUIRED)
    try:
        yield from run.runtime.rest.before_cleanup(run)
        yield from execute(run, spec.lifecycle.cleanup)
        yield from run.runtime.rest.after_cleanup(run)
    except Exception as exc:  # noqa: BLE001 - always drain children and verify postconditions
        run.fail(exc, Category.CLEANUP)
        run.runtime.fault_run(run)
        yield from stop_children(run.children)
    outcome = {
        Outcome.SUCCESS: "success",
        Outcome.FAILED: "failure",
        Outcome.CANCELLED: "cancellation",
    }[run.outcome]
    checks = [c for c in spec.lifecycle.postconditions if outcome in c.outcomes]
    try:
        check(checks, run.handler)
    except Exception as exc:  # noqa: BLE001 - an unreadable state also requires recovery
        run.fail(exc, Category.POSTCONDITION)
        if spec.lifecycle.recovery is None:
            run.runtime.fault_run(run, Health.ASSISTANCE_REQUIRED)
            return
        run.transition(Phase.RECOVERING)
        run.exit_deadline = run.runtime.clock() + spec.timeouts.recovery_s
        try:
            yield from execute(run, spec.lifecycle.recovery)
            check(checks, run.handler)
            run.fields["recovered"] = True
            if not run.runtime.fault:
                run.runtime.health = Health.DEGRADED
        except Exception as recovery_error:  # noqa: BLE001 - escalate any unresolved recovery
            run.fail(recovery_error, Category.RECOVERY)
            run.runtime.fault_run(run, Health.ASSISTANCE_REQUIRED)
            yield from stop_children(run.children)


def abort_exit(run, reason):
    """Last resort when a cleanup tree exceeds its budget. Never start more work."""
    for child in list(run.children.values()):
        abort_exit(child, reason)
    run.driver.close()
    run.fail(BehaviorFailure(reason), Category.TIMEOUT)
    if run.acquired or run.handler_started:
        try:
            run.close_handler()
        except Exception as exc:  # noqa: BLE001 - preserve the deadline fault even if closing fails
            run.runtime.resources.unsafe_outputs.update(run.started_writes)
            run.fail(exc, Category.CLEANUP)
    run.runtime.fault_run(run, Health.ASSISTANCE_REQUIRED)
    run.runtime.complete(run)


def advance(run):
    if run.phase == Phase.TERMINATED:
        return
    if run.phase not in (Phase.FINALIZING, Phase.RECOVERING):
        try:
            if run.outcome == Outcome.FAILED:
                pass  # A peer's handoff already recorded this owner's failed stop.
            elif run.cancel_reason:
                run.outcome = Outcome.CANCELLED
                run.fields = {"reason": run.cancel_reason}
            else:
                guard(run)
                next(run.driver)
                return
        except StopIteration as done:
            run.outcome = Outcome.SUCCESS
            run.fields = {"reason": "completed", "result": done.value}
        except Exception as exc:  # noqa: BLE001 - handler failures must enter finalization
            run.fail(exc, run.category)
            if run.fields["category"] == Category.CLEANUP:
                run.runtime.fault_run(run)
        run.driver.close()
        # Voluntary suspension releases reservations, not the duty to close.
        if not run.acquired and run.suspension_reason != "voluntary":
            run.runtime.complete(run)
            return
        run.driver = finish(run)
    elif run.runtime.clock() >= run.exit_deadline:
        abort_exit(run, "recovery_timeout" if run.phase == Phase.RECOVERING else "cleanup_timeout")
        return
    try:
        next(run.driver)
    except StopIteration:
        run.runtime.complete(run)
    except Exception as exc:  # noqa: BLE001 - last resort to release reservations on exit
        run.fail(exc, Category.CLEANUP)
        run.runtime.fault_run(run, Health.ASSISTANCE_REQUIRED)
        run.runtime.complete(run)
