"""Reservations belong to roots. Child grants cannot outlive their parent."""

from collections import defaultdict
from dataclasses import dataclass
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
        self.loans = {}
        self.delegations = {}

    def free_period(self, key):
        return None if self.owners.get(key) else self.free.get(key, self.initial)

    def snapshot(self):
        return {key: {run.id: mode for run, mode in owners.items()} for key, owners in self.owners.items()}

    def permits(self, run, key, mode):
        if run.parent:
            held = self.delegations.get(run, {}).get(key)
        else:
            held = self.owners.get(key, {}).get(run)
        return held in ("write", mode) and not any(
            child.parent is run and key in claims and "write" in (claims[key], mode)
            for child, claims in self.delegations.items()
        )

    def acquire(self, run):
        if run.parent:
            claims = run.entry.claims
            if not all(self.permits(run.parent, r, mode) for r, mode in claims.items()):
                raise BehaviorFailure("delegation_conflict")
            self.delegations[run] = claims
            return

        rules = run.entry.interrupts
        loans = defaultdict(set)
        blocked, interrupts = set(), set()
        for key, mode in run.entry.claims.items():
            for owner, held in self.owners.get(key, {}).items():
                if mode == held == "read":
                    continue
                if (
                    run.requested and held == mode == "write"
                    and key not in self.loans
                    and run.name in owner.entry.lends_to
                    and owner.phase in (Phase.RUNNING, Phase.SUSPENDED)
                    and not owner.children
                ):
                    loans[owner].add(key)
                elif owner.name in rules and (run.requested or rules[owner.name]):
                    interrupts.add(owner)
                else:
                    blocked.add(owner.id)
        if blocked:
            raise BehaviorFailure("resource_busy", ", ".join(sorted(blocked)))
        if interrupts:
            for owner in interrupts:
                owner.cancel("interrupted")
            raise BehaviorFailure("interrupt_pending")

        # Keep the ownership table untouched until every callback succeeds.
        attempted = []
        try:
            for owner, keys in loans.items():
                attempted.append((owner, frozenset(keys)))
                owner.handler.lend(frozenset(keys), True)
        except Exception as exc:
            errors = []
            for owner, keys in reversed(attempted):
                try:
                    owner.handler.lend(keys, False)
                except Exception as error:  # noqa: BLE001 - attempt rollback for every lender
                    errors.append(str(error))
            if errors:
                raise BehaviorFailure(
                    "rollback_failed", str(errors), category=FailureCategory.CLEANUP
                ) from exc
            raise BehaviorFailure("loan_failed", str(exc)) from exc

        for owner, keys in loans.items():
            for key in keys:
                del self.owners[key][owner]
                self.loans[key] = (owner, run)
            owner.transition(Phase.SUSPENDED)
            owner.record("lent")
        for key, mode in run.entry.claims.items():
            self.owners[key][run] = mode

    def release(self, run):
        if run.parent:
            self.delegations.pop(run, None)
            return
        for owners in self.owners.values():
            owners.pop(run, None)
        returns = defaultdict(set)
        for key, (owner, borrower) in list(self.loans.items()):
            if owner is run:
                del self.loans[key]
            elif borrower is run:
                del self.loans[key]
                self.owners[key][owner] = "write"
                returns[owner].add(key)
        for key in run.entry.claims:
            if not self.owners[key]:
                previous = self.free.get(key, self.initial)
                self.free[key] = FreePeriod(self.clock(), run.name, previous.generation + 1)
        errors = []
        for owner, keys in returns.items():
            try:
                owner.handler.lend(frozenset(keys), False)
                owner.record("returned")
                if owner.phase == Phase.SUSPENDED and not any(
                    lender is owner for lender, _ in self.loans.values()
                ):
                    owner.transition(Phase.RUNNING)
            except Exception as exc:  # noqa: BLE001 - return other loans even if a callback fails
                errors.append(str(exc))
        if errors:
            raise BehaviorFailure("resource_return_failed", str(errors), category=FailureCategory.CLEANUP)
