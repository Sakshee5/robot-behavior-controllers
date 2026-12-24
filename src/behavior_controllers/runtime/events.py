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
    can_trigger_actions: bool

    def matches(self, selector):
        return selector.event == self.event and selector.source in ("", self.source)


@dataclass(frozen=True)
class Activity:
    """Read-only lifecycle facts. They cannot trigger a second execution."""
    event: str
    name: str
    run_id: str
    root_id: str
    origin: str
    authority: str
    at: float
    status: str = ""
    reason: str = ""
    notice: str = ""
    speech: str = "silent"
    cancelled_by: str = ""
    cancel_authority: str = ""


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

    def activity(self, run, event):
        if run.spec.launch:
            return
        comm = run.spec.communication
        notice = comm.activity_notice
        if not notice and run.authority == "background" and not run.parent:
            notice = run.spec.description
        fact = Activity(
            event, run.name, run.id, run.root_id, run.origin["origin"], run.authority, self.runtime.clock(),
            status=run.outcome or "", reason=run.fields.get("reason", ""), notice=notice, speech=comm.speech,
            cancelled_by=run.cancellation.get("cancelled_by", ""),
            cancel_authority=run.cancellation.get("cancel_authority", ""),
        )
        for observer in self.runtime.active.values():
            if observer.spec.communication.controls_runs and observer.live and not observer.paused:
                observer.activities.append(fact)

    def publish(self, run, event, payload, observed_at=None):
        if len(self.events) >= 1024:
            raise ValueError("Event queue full")
        stamp = self.runtime.clock() if observed_at is None else observed_at
        # A service can publish earlier in the same tick that completes wake.
        # Capture eligibility now, before dispatch sees the new state.
        self.events.append(Observation(
            event, run.name, run.id, stamp, deepcopy(payload), run.event_path,
            can_trigger_actions=self.runtime.can_trigger_actions,
        ))

    def pending(self, event):
        return any(observation.event == event for observation in self.events)

    def dispatch(self):
        # Retry only the pending starts. Listeners already received the observation.
        yielding = list(self.deferred.items())
        self.deferred.clear()
        # Deliver a snapshot so handlers cannot reenter the controller recursively.
        for _ in range(len(self.events)):
            if not self.runtime.ready:
                return []
            observation = self.events.popleft()
            allow_actions = observation.can_trigger_actions and self.runtime.can_trigger_actions
            for run in self.runtime.active.values():
                if not allow_actions and not run.spec.execution.continue_during_rest:
                    continue
                if (run.phase in (Phase.RUNNING, Phase.SUSPENDED) and not run.cancel_reason and not run.paused
                        and run.started_at <= observation.observed_at and run.name not in observation.path
                        and any(observation.matches(t) for t in run.spec.communication.listens)):
                    run.inbox.append(deepcopy(observation))
                    run.record(f"received:{observation.event}")
            if not allow_actions:
                continue
            delivered = set()
            for name, trigger in self.subscriptions:
                # An earlier subscriber may have started rest in this pass.
                if not self.runtime.can_trigger_actions:
                    break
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
            if not rt.can_trigger_actions:
                self.deferred.clear()
                break
            claims = rt.plan.entries[name].resources.required
            if rt.resources.foreground_pending(rt.active.values(), claims):
                # Keep at most the latest blocked event for each yielding behavior.
                self.deferred[name] = observation
            else:
                self.start(name, observation)

    def start(self, name, observation):
        self.runtime.spawn(name, observation.payload, "event", event_path=observation.path,
                           origin={"origin": observation.source, "source_run_id": observation.source_run_id,
                                   "trigger_event": observation.event})
