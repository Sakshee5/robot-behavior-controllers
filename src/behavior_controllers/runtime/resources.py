"""Only the controller thread mutates this board. One operation slot per behavior."""
from ..behaviors.schema.contract import Failure


class Board:
    def __init__(self):
        self.owners = {}
        self.loans = {}

    def acquire(self, run):
        conflicts, loans = set(), []
        for resource, mode in run.entry.claims.items():
            for other, held in self.owners.get(resource, {}).items():
                if mode == held == "read":
                    continue
                if (mode == held == "write" and other.name in run.entry.spec.borrow_from
                        and run.name in other.entry.spec.lends and resource not in self.loans):
                    loans.append((resource, other))
                else:
                    conflicts.add(other.id)
        if conflicts:
            raise Failure("resource_busy", ", ".join(sorted(conflicts)))
        # v1 supports one temporarily transferred output per borrower.
        if len(loans) > 1:
            raise Failure("multiple_loans_unsupported")
        for resource, lender in loans:
            lender.handler.lend(True)
            del self.owners[resource][lender]
            self.loans[resource] = (lender, run)
            lender.events.append("lent")
        for resource, mode in run.entry.claims.items():
            self.owners.setdefault(resource, {})[run] = mode

    def release(self, run):
        for owners in self.owners.values():
            owners.pop(run, None)
        for resource, (lender, borrower) in list(self.loans.items()):
            if run is lender:
                del self.loans[resource]
            elif run is borrower:
                del self.loans[resource]
                self.owners[resource][lender] = "write"
                lender.handler.lend(False)
                lender.events.append("returned")

    def snapshot(self):
        return {r: {owner.id: mode for owner, mode in entries.items()}
                for r, entries in self.owners.items()}
