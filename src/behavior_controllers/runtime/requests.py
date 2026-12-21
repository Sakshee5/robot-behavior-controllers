"""Serialized requests between independent roots. Only a new run grants ticket ownership."""

from collections import deque
from copy import deepcopy

from ..schema.lifecycle import Phase
from ..schema.triggers import VOLUNTEERED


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

    def owns(self, run_id):
        return self._run is not None and self._run.id == run_id and self._run.origin is self._origin


class Requests:
    def __init__(self, runtime):
        self.runtime = runtime
        self.pending = deque()

    def commands(self, source):
        return {name: self.runtime.plan.entries[name].spec for name in source.entry.delegates}

    def active(self, source):
        return (self.runtime.ready and not source.cancel_reason and not source.paused
                and source.phase in (Phase.RUNNING, Phase.SUSPENDED))

    def submit(self, source, name, arguments, call_id, requested):
        if name not in source.entry.delegates:
            raise ValueError(f"Unavailable delegated behavior: {name}")
        if type(requested) is not bool or not isinstance(call_id, str) or not 0 < len(call_id) <= 256:
            raise ValueError("Invalid request origin")
        if not requested and VOLUNTEERED not in self.runtime.plan.entries[name].spec.activation.triggers:
            raise ValueError(f"{name} requires a direct request")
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
