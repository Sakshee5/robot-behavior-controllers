"""Reservations belong to roots. Child grants cannot outlive their parent."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from time import monotonic

from ..schema.lifecycle import BehaviorFailure, FailureCategory, Phase


@dataclass(frozen=True)
class FreePeriod:
    since: float
    previous: str | None = None
    generation: int = 0


class ResourceManager:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.initial = FreePeriod(clock())
        self.free = {}
        self.owners = defaultdict(dict)
        # A failed final stop outlives its reservation, including child delegations.
        self.unsafe_outputs = set()
        # Each stack contains the original lender through the current writer.
        self.loans = {}
        self._preparing = {}  # Lender -> (requester, keys) awaiting stop confirmation.
        self.delegations = {}
        self.transferring = False

    def free_period(self, key):
        return None if self.owners.get(key) else self.free.get(key, self.initial)

    def foreground_busy(self, key):
        """Optional effects and yielding idle work need not suppress a foreground alert."""
        return any(key in owner.entry.resources.required and not owner.spec.resources.policy.yield_to_optional
                   for owner in self.owners.get(key, ()))

    def snapshot(self):
        return {key: {run.id: mode for run, mode in owners.items()} for key, owners in self.owners.items()}

    def is_preparing_loan(self, run) -> bool:
        """Is this lender still confirming that its writes have stopped?"""
        return run in self._preparing

    def lent_resources(self, run) -> frozenset[str]:
        """Every run before the current writer in a loan stack is a lender."""
        return frozenset(key for key, stack in self.loans.items() if run in stack[:-1])

    def for_run(self, run):
        """Report present ownership separately from permissions in the plan."""
        held = ({key: owners[run] for key, owners in self.owners.items() if run in owners}
                if not run.parent else dict(self.delegations.get(run, {})))
        borrowed, lent = {}, {}
        for key, stack in self.loans.items():
            for owner, borrower in pairwise(stack):
                if run is borrower:
                    borrowed[key] = {"name": owner.name, "run_id": owner.id}
                if run is owner:
                    lent[key] = {"name": borrower.name, "run_id": borrower.id}
        return {"held": held, "borrowed_from": borrowed, "lent_to": lent,
                "optional_held": sorted(run.optional_handles), "optional_errors": dict(run.optional_errors)}

    def permits(self, run, key, mode):
        if run.parent:
            held = self.delegations.get(run, {}).get(key)
        else:
            held = self.owners.get(key, {}).get(run)
        return held in ("write", mode) and not any(
            child.parent is run and key in claims and "write" in (claims[key], mode)
            for child, claims in self.delegations.items()
        )

    @staticmethod
    def foreground_pending(active, claims):
        """Protect the whole request while an interruption or wait is outstanding."""
        for run in active:
            if (run.phase != Phase.ACQUIRING or run.parent or run.cancel_reason
                    or run.spec.resources.policy.yield_to_optional):
                continue
            other = run.entry.resources.required
            if any(key in other and "write" in (mode, other[key]) for key, mode in claims.items()):
                return True
        return False

    def dispatch_optional(self, active):
        """Consume one pass of demand after foreground starts and before idle events."""
        for run in active:
            if not run.optional_requests:
                continue
            demand, run.optional_requests = run.optional_requests, {}
            if run.cancel_reason or run.phase not in (Phase.RUNNING, Phase.SUSPENDED):
                continue
            for name, arguments in demand.items():
                claims = run.entry.resources.optional[name]
                if self.foreground_pending(active, claims):
                    continue
                conflicts = {
                    owner for key, mode in claims.items()
                    for owner, held in self.owners.get(key, {}).items()
                    if "write" in (mode, held)
                }
                if conflicts:
                    if all(owner.spec.resources.policy.yield_to_optional or
                           (run.authority != "background" and owner.authority == "background" and owner.started_at <= run.started_at)
                           for owner in conflicts):
                        for owner in conflicts:
                            owner.cancel("interrupted", by=run.name, authority=run.authority)
                    continue
                # The controller is serialized. Publish only successful starts.
                session = run.runtime.sessions[run.entry.bindings[name].provider]
                try:
                    handle = session.start(name, arguments)
                except Exception as exc:
                    self._optional_failure(run, name, exc)
                    continue
                for key, mode in claims.items():
                    self.owners[key][run] = mode
                run.optional_handles[name] = handle
                run.record(f"acquired:{name}")
                if not run.entry.resources.required_writes() and len(run.optional_handles) == 1:
                    if run.announced:
                        run.runtime.events.activity(run, "resumed")
                    else:
                        run.announce()

    @staticmethod
    def _optional_failure(run, name, exc):
        # Suppress repeated starts until the handler explicitly resets the effect.
        run.optional_errors[name] = str(exc) or type(exc).__name__
        run.record(f"optional_failed:{name}")

    def poll_optional(self, run):
        for name, handle in list(run.optional_handles.items()):
            try:
                status = handle.poll()["status"]
                if status not in ("running", "completed", "cancelled"):
                    raise RuntimeError(f"Unexpected operation status: {status}")
            except Exception as exc:
                self._optional_failure(run, name, exc)
                self.stop_optional(run, name)
            else:
                if status != "running":
                    self._release_optional(run, name)

    def _mark_free(self, key, run):
        if not self.owners[key]:
            previous = self.free.get(key, self.initial)
            self.free[key] = FreePeriod(self.clock(), run.name, previous.generation + 1)

    def _release_optional(self, run, name):
        del run.optional_handles[name]
        for key in run.entry.resources.optional[name]:
            del self.owners[key][run]
            self._mark_free(key, run)
        run.record(f"relinquished:{name}")
        if (not run.optional_handles and not run.entry.resources.required_writes()
                and run.live and not run.spec.launch):
            run.runtime.events.activity(run, "paused")

    def stop_optional(self, run, name):
        """Retain the grant if the adapter cannot confirm a synchronous stop."""
        try:
            run.optional_handles[name].cancel()
        except Exception as exc:
            raise BehaviorFailure("relinquish_failed", f"{run.name}.{name}: {exc}",
                                  category=FailureCategory.CLEANUP) from exc
        self._release_optional(run, name)

    def end_optional(self, run):
        run.optional_requests.clear()
        errors = []
        for name in list(run.optional_handles):
            try:
                self.stop_optional(run, name)
            except BehaviorFailure as exc:
                self.unsafe_outputs.update(key for key, mode in run.entry.resources.optional[name].items()
                                           if mode == "write")
                errors.append(str(exc))
        if errors:
            raise BehaviorFailure("relinquish_failed", ", ".join(errors), category=FailureCategory.CLEANUP)

    @staticmethod
    def _live_lender(owner):
        return owner.live and not owner.children

    def cancel_preparation(self, run):
        # A waiting borrower can time out or be cancelled before it owns anything.
        for owner, (borrower, keys) in list(self._preparing.items()):
            if owner is run or borrower is run:
                del self._preparing[owner]
                if owner is not run and self._live_lender(owner):
                    try:
                        owner.handler.resume(keys)
                    except Exception as exc:  # noqa: BLE001 - a failed rollback must fault the owner
                        owner.fail(exc, FailureCategory.CLEANUP)
                        owner.runtime.fault_run(owner)

    def acquire(self, run):
        if run.parent:
            claims = run.entry.resources.required
            if not all(self.permits(run.parent, r, mode) for r, mode in claims.items()):
                raise BehaviorFailure("delegation_conflict")
            self.delegations[run] = claims
            return

        rules = run.entry.resources.interrupts
        claims = run.entry.resources.required
        if self.unsafe_outputs.intersection(claims):
            raise BehaviorFailure("unsafe_output", category=FailureCategory.RESOURCE)
        loans = defaultdict(set)
        revoke = {}  # Ordered set of (owner, operation), even for multiple conflicting keys.
        blocked, interrupts = set(), set()
        for key, mode in claims.items():
            for owner, held in self.owners.get(key, {}).items():
                if mode == held == "read":
                    continue
                optional = next((name for name in owner.optional_handles
                                 if key in owner.entry.resources.optional[name]), None)
                if optional is not None:
                    if run.spec.resources.policy.yield_to_optional:
                        blocked.add(owner.id)
                    else:
                        revoke[owner, optional] = None
                elif owner in self._preparing and self._preparing[owner][0] is not run:
                    blocked.add(owner.id)
                elif (
                    (run.authority == "explicit" or (run.authority == "background" and run.name in owner.entry.resources.background_borrowers))
                    and held == mode == "write"
                    and key in owner.entry.resources.lends_to.get(run.name, ())
                    and self._live_lender(owner)
                ):
                    loans[owner].add(key)
                elif (run.authority != "background" and owner.authority == "background"
                      and not run.spec.resources.policy.yield_to_optional):
                    interrupts.add(owner)
                elif (run.authority != "background" and owner.name in rules
                      and (run.authority == "explicit" or rules[owner.name].automatic)):
                    interrupts.add(owner)
                else:
                    blocked.add(owner.id)
        if blocked:
            raise BehaviorFailure("resource_busy", ", ".join(sorted(blocked)))
        if interrupts:
            for owner in interrupts:
                owner.cancel("interrupted", by=run.name, authority=run.authority)
            raise BehaviorFailure("interrupt_pending")

        # Preflight all required claims and prepare loans before stopping any
        # optional work. A failed stop is a fault, never permission to proceed.
        attempted = []
        revoking = None
        self.transferring = True
        try:
            for owner, keys in loans.items():
                keys = frozenset(keys)
                self._preparing.pop(owner, None)
                attempted.append((owner, keys))
                if owner.handler.suspend(keys) is False:
                    # Leave ownership unchanged. Recheck the entire request on
                    # the next acquisition pass, including competing claims.
                    if run.phase == Phase.ACQUIRING:
                        self._preparing[owner] = (run, keys)
                        attempted.pop()
                    raise BehaviorFailure("loan_pending")
            for owner, name in revoke:
                revoking = owner
                self.stop_optional(owner, name)
        except Exception as exc:
            self.transferring = False  # Rollback may restart the original lender.
            if attempted and revoking is None and getattr(exc, "reason", None) == "relinquish_failed":
                owner, keys = attempted[-1]
                self.unsafe_outputs.update(keys)
                owner.fail(exc, FailureCategory.CLEANUP)
                owner.runtime.fault_run(owner)
            if revoking is not None:
                revoking.fail(exc, FailureCategory.CLEANUP)
                revoking.runtime.fault_run(revoking)
            errors = []
            for owner, keys in reversed(attempted):
                # A failed optional stop can also have failed a prepared lender.
                if not self._live_lender(owner):
                    continue
                try:
                    owner.handler.resume(keys)
                except Exception as error:  # noqa: BLE001 - attempt rollback for every lender
                    errors.append(str(error))
            if errors:
                raise BehaviorFailure(
                    "rollback_failed", str(errors), category=FailureCategory.CLEANUP
                ) from exc
            if revoking is not None or getattr(exc, "reason", None) == "loan_pending":
                raise
            raise BehaviorFailure("loan_failed", str(exc)) from exc
        finally:
            self.transferring = False

        for owner, keys in loans.items():
            for key in keys:
                del self.owners[key][owner]
                self.loans.setdefault(key, [owner]).append(run)
            owner.transition(Phase.SUSPENDED)
            owner.record("lent")
        for key, mode in claims.items():
            self.owners[key][run] = mode

    def release(self, run):
        if run.parent:
            self.delegations.pop(run, None)
            return
        released = []
        for key, owners in self.owners.items():
            if owners.pop(run, None) is not None:
                released.append(key)
        # Only a failed stop can leave optional handles at terminal release.
        run.optional_handles.clear()
        returns = defaultdict(set)
        for key, stack in list(self.loans.items()):
            if run not in stack:
                continue
            returning = stack[-1] is run
            stack.remove(run)
            # Removing a suspended run leaves the current writer undisturbed.
            if returning:
                while stack and not self._live_lender(stack[-1]):
                    stack.pop()
                if run.runtime.fault or key in self.unsafe_outputs:
                    for lender in stack:
                        lender.cancel("controller_fault")
                    stack.clear()
                elif stack:
                    owner = stack[-1]
                    self.owners[key][owner] = "write"
                    returns[owner].add(key)
            if len(stack) < 2:
                del self.loans[key]
        for key in released:
            self._mark_free(key, run)
        errors = []
        for owner, keys in returns.items():
            try:
                owner.handler.resume(frozenset(keys))
                owner.record("returned")
                if owner.phase == Phase.SUSPENDED and not self.lent_resources(owner):
                    owner.transition(Phase.RUNNING)
            except Exception as exc:  # noqa: BLE001 - return other loans even if a callback fails
                errors.append(str(exc))
        if errors:
            raise BehaviorFailure("resource_return_failed", str(errors), category=FailureCategory.CLEANUP)
