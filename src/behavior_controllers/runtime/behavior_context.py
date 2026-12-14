"""Access to declared streams, operations, producer outputs and events."""

from ..schema.lifecycle import BehaviorFailure, FailureCategory, Phase
from .validation import validate_payload


class BehaviorContext:
    def __init__(self, runtime, run):
        self.runtime = runtime
        self.run = run
        self.clock = runtime.clock
        self.model_factory = runtime.model_factory

    @property
    def accepting_requests(self):
        return self.runtime.ready

    @property
    def reminders(self):
        return self.runtime.reminders

    @property
    def sleep(self):
        return self.runtime.sleep

    def observations(self):
        while self.run.inbox:
            yield self.run.inbox.popleft()

    def free_period(self, resource):
        return self.runtime.resources.free_period(resource)

    def commands(self):
        return self.runtime.requests.commands(self.run)

    def request(self, name, arguments, call_id, *, requested=False):
        return self.runtime.requests.submit(self.run, name, arguments, call_id, requested)

    def interface(self, name):
        manifest = self.runtime.plan.manifests[self.run.entry.ports[name]]
        return manifest["streams"].get(name) or manifest["operations"][name]

    def read_since(self, name, cursor):
        return self.runtime.sessions[self.run.entry.ports[name]].read_since(name, cursor)

    def emit(self, name, payload=None, *, observed_at=None):
        if self.run.phase not in (Phase.RUNNING, Phase.SUSPENDED):
            raise BehaviorFailure("event_outside_execution")
        if name not in self.run.spec.emits:
            raise ValueError(f"Undeclared event {name}")
        data = validate_payload(self.run.spec.emits[name], {} if payload is None else payload)
        self.runtime.events.publish(self.run, name, data, observed_at)
        self.run.record(name)

    def output(self, name):
        if name not in self.run.entry.dependencies:
            raise ValueError("Undeclared dependency")
        return self.runtime.ready_producer(name).output

    def latest(self, name):
        return self.runtime.sessions[self.run.entry.ports[name]].latest(name)

    def start(self, name, arguments):
        if self.run.phase not in (Phase.RUNNING, Phase.SUSPENDED):
            raise BehaviorFailure("operation_outside_execution")
        key = self.run.entry.ports[name]
        claims = self.runtime.plan.manifests[key]["operations"][name]["claims"]
        for resource, mode in claims.items():
            if not self.runtime.resources.permits(self.run, resource, mode):
                raise BehaviorFailure("claim_missing", resource, category=FailureCategory.RESOURCE)
        return self.runtime.sessions[key].start(name, arguments)

    @staticmethod
    def finished(handle):
        status = handle.poll()["status"]
        if status not in ("running", "completed"):
            raise BehaviorFailure("execution_failed", status)
        return status == "completed"
