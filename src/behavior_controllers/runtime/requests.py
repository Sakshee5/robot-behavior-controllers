"""Serialized requests between independent roots. Only a new run grants cancellation rights."""

from collections import deque
from copy import deepcopy

from ..schema.lifecycle import Phase
from ..schema.triggers import EXPLICIT


class Ticket:
    def __init__(self, source, call_id):
        self._origin = {"source_run_id": source.id, "call_id": call_id}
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

    def cancel(self):
        if self._run is None or self._run.origin is not self._origin:
            raise ValueError("Request does not own this run")
        self._run.cancel()


class Requests:
    def __init__(self, runtime):
        self.runtime = runtime
        self.pending = deque()

    def commands(self, source):
        return {name: entry.spec for name, entry in self.runtime.plan.entries.items()
                if name in source.spec.communication.delegates and EXPLICIT in entry.spec.activation.triggers}

    def active(self, source):
        return (self.runtime.ready and not source.cancel_reason and not source.paused
                and source.phase in (Phase.RUNNING, Phase.SUSPENDED))

    def submit(self, source, name, arguments, call_id, requested):
        if name not in self.commands(source):
            raise ValueError(f"Unavailable delegated behavior: {name}")
        if type(requested) is not bool or not isinstance(call_id, str) or not 0 < len(call_id) <= 256:
            raise ValueError("Invalid request origin")
        if not self.active(source):
            raise ValueError("Inactive requester")
        if len(self.pending) >= 64:
            raise ValueError("Request queue full")
        ticket = Ticket(source, call_id)
        trigger = "delegated" if requested else "volunteered"
        self.pending.append((source, name, deepcopy(arguments), trigger, ticket))
        return ticket

    def dispatch(self):
        for _ in range(len(self.pending)):
            source, name, arguments, trigger, ticket = self.pending.popleft()
            if not self.active(source) or name in source.event_path:
                ticket.error = "Inactive or recursive request"
                continue
            ticket._run = self.runtime.spawn(name, arguments, trigger, event_path=source.event_path,
                                             origin=ticket._origin)
