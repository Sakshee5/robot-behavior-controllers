"""In-memory timer queue and event delivery on the serialized controller loop."""

from collections import deque
from copy import deepcopy
from uuid import uuid4

from ..schema.triggers import SCHEDULED
from .validation import duration, validate_payload


class Scheduler:
    def __init__(self, runtime):
        self.runtime = runtime
        self.events = deque()
        self.schedules = {}
        self.subscriptions = []

    def initialize(self):
        for name, entry in self.runtime.plan.entries.items():
            for trigger in entry.spec.triggers:
                if trigger.kind == "periodic":
                    self.schedule(
                        name, trigger.arguments, trigger.interval_s, trigger.interval_s, periodic=True
                    )
                if trigger.kind == "event":
                    self.subscriptions.append((name, trigger))

    def schedule(self, name, arguments=None, delay_s=0, interval_s=None, *, periodic=False):
        entry = self.runtime.plan.entries.get(name)
        if not entry or not periodic and SCHEDULED not in entry.spec.triggers:
            raise ValueError("Unavailable scheduled behavior")
        if interval_s is not None:
            duration(interval_s)
        args = validate_payload(entry.spec.arguments, {} if arguments is None else arguments, defaults=True)
        key = uuid4().hex
        self.schedules[key] = {
            "schedule_id": key,
            "name": name,
            "arguments": args,
            "interval_s": interval_s,
            "due": self.runtime.clock() + duration(delay_s, allow_zero=True),
        }
        return self.describe(key)

    def describe(self, key):
        task = self.schedules[key]
        return {
            "schedule_id": key,
            "name": task["name"],
            "interval_s": task["interval_s"],
            "delay_s": max(0, task["due"] - self.runtime.clock()),
            "last_run_id": task.get("last_run_id"),
        }

    def cancel(self, key):
        receipt = self.describe(key)
        del self.schedules[key]
        return receipt

    def publish(self, run, event, payload):
        if len(self.events) >= 1024:
            raise ValueError("Event queue full")
        self.events.append((run.name, event, deepcopy(payload), run.event_path))

    def dispatch(self):
        # Deliver a snapshot so handlers cannot reenter the controller recursively.
        for _ in range(len(self.events)):
            source, event, payload, path = self.events.popleft()
            for name, trigger in self.subscriptions:
                if not self.runtime.ready:
                    return
                if (
                    name not in path
                    and trigger.event == event
                    and (not trigger.source or trigger.source == source)
                ):
                    self.runtime.spawn(name, payload, "event", event_path=path)
        now = self.runtime.clock()
        for key, task in list(self.schedules.items()):
            if not self.runtime.ready:
                return
            if task["due"] > now:
                continue
            run = self.runtime.spawn(task["name"], task["arguments"], "scheduled")
            task["last_run_id"] = run.id
            if task["interval_s"] is None:
                del self.schedules[key]
            else:
                # Coalesce missed ticks instead of replaying a backlog of robot commands.
                task["due"] = now + task["interval_s"]
