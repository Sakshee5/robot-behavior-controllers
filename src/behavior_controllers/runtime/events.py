"""Queued event delivery on the serialized controller loop."""

from collections import deque
from copy import deepcopy
from dataclasses import dataclass

from ..schema.lifecycle import Phase


@dataclass(frozen=True)
class Observation:
    event: str
    source: str
    source_run_id: str
    observed_at: float
    payload: dict
    path: tuple

    def matches(self, selector):
        return selector.event == self.event and selector.source in ("", self.source)


class EventDispatcher:
    def __init__(self, runtime):
        self.runtime = runtime
        self.events = deque()
        self.deferred = {}
        self.subscriptions = []
        for name, entry in runtime.plan.entries.items():
            for trigger in entry.spec.activation.triggers:
                if trigger.kind == "event":
                    self.subscriptions.append((name, trigger))

    def publish(self, run, event, payload, observed_at=None):
        if len(self.events) >= 1024:
            raise ValueError("Event queue full")
        stamp = self.runtime.clock() if observed_at is None else observed_at
        self.events.append(Observation(event, run.name, run.id, stamp, deepcopy(payload), run.event_path))

    def pending(self, event):
        return any(observation.event == event for observation in self.events)

    def dispatch(self):
        # Retry only the pending starts. Listeners already received the observation.
        yielding = list(self.deferred.items())
        self.deferred.clear()
        # Deliver a snapshot so handlers cannot reenter the controller recursively.
        for _ in range(len(self.events)):
            observation = self.events.popleft()
            for run in self.runtime.active.values():
                if (run.phase in (Phase.RUNNING, Phase.SUSPENDED) and not run.cancel_reason and not run.paused
                        and run.started_at <= observation.observed_at and run.name not in observation.path
                        and any(observation.matches(t) for t in run.spec.communication.listens)):
                    run.inbox.append(deepcopy(observation))
                    run.record(f"received:{observation.event}")
            delivered = set()
            for name, trigger in self.subscriptions:
                if not self.runtime.ready:
                    return []
                if (
                    name not in observation.path
                    and name not in delivered
                    and observation.matches(trigger)
                ):
                    delivered.add(name)
                    if self.runtime.plan.entries[name].spec.resources.policy.yield_to_optional:
                        yielding.append((name, observation))
                    else:
                        self.start(name, observation)
        return yielding

    def dispatch_yielding(self, yielding):
        rt = self.runtime
        for name, observation in yielding:
            if not rt.ready or rt.rest.mode != "awake":
                self.deferred.clear()
                break
            claims = rt.plan.entries[name].resources.required
            if rt.resources.foreground_pending(rt.active.values(), claims):
                # Keep at most the latest blocked event for each yielding behavior.
                self.deferred[name] = observation
            else:
                self.start(name, observation)

    def start(self, name, observation):
        # Observations can still reach listeners during rest, but an automatic
        # action must not run (or be replayed later) until the robot is awake.
        if self.runtime.rest.mode != "awake":
            return
        self.runtime.spawn(name, observation.payload, "event", event_path=observation.path,
                           origin={"source_run_id": observation.source_run_id,
                                   "trigger_event": observation.event})
