"""Serialized requests between independent roots."""

from collections import deque
from copy import deepcopy


class Ticket:
    def __init__(self, source, call_id, requested, background=False):
        self._origin = {"source_run_id": source.id, "call_id": call_id, "requested": requested}
        if background:
            self._origin["background"] = True
        self._run = None
        self.error = None

    def receipt(self):
        if self.error:
            return {"status": "FAILED", "detail": self.error}
        if self._run is None:
            return None
        receipt = self._run.receipt()
        if self._run.origin is not self._origin:
            receipt["reused"] = True
        return receipt


class Requests:
    def __init__(self, runtime):
        self.runtime = runtime
        self.pending = deque()

    def commands(self, source):
        return {name: self.runtime.plan.entries[name].spec for name in source.entry.delegates}

    def active(self, source):
        # A continuing service can inspect and cancel runs during rest.
        # Starting another root requires the separate lifecycle permission.
        return self.runtime.ready and source.live and not source.paused

    def submit(self, source, name, arguments, call_id, *, requested, background=False):
        if name not in source.entry.delegates:
            raise ValueError(f"Unavailable delegated behavior: {name}")
        if type(requested) is not bool or not isinstance(call_id, str) or not 0 < len(call_id) <= 256:
            raise ValueError("Invalid request origin")
        if type(background) is not bool or (requested and background):
            raise ValueError("A background request cannot be user-requested")
        ticket = Ticket(source, call_id, requested, background)
        if reason := self.runtime.action_block_reason:
            # Do not enqueue work that could escape on the final wake tick.
            ticket.error = reason
            return ticket
        if not self.active(source):
            raise ValueError("Inactive requester")
        if len(self.pending) >= 64:
            raise ValueError("Request queue full")
        self.pending.append((source, name, deepcopy(arguments), ticket))
        return ticket

    def dispatch(self):
        # A person may speak after a service has already proposed an activity
        # in this tick. Don't start a committed gesture ahead of that command.
        user_pending = any(ticket._origin["requested"] for _, _, _, ticket in self.pending)
        for _ in range(len(self.pending)):
            source, name, arguments, ticket = self.pending.popleft()
            if user_pending and ticket._origin.get("background"):
                ticket.error = "Superseded by a human request"
                continue
            if reason := self.runtime.action_block_reason:
                ticket.error = reason
                continue
            if not self.active(source) or name in source.event_path:
                ticket.error = "Inactive or recursive request"
                continue
            ticket._run = self.runtime.spawn(name, arguments, "delegated", event_path=source.event_path,
                                             origin=ticket._origin)
