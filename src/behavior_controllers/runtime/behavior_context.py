"""Access to declared streams, operations, producer outputs and events."""

from ..schema.lifecycle import BehaviorFailure, FailureCategory, Phase
from .validation import validate_payload


class BehaviorContext:
    def __init__(self, runtime, run):
        self.runtime = runtime
        self.run = run
        self.clock = runtime.clock
        self.model_factory = runtime.model_factory

    def emit(self, name, payload=None):
        if self.run.phase not in (Phase.RUNNING, Phase.SUSPENDED):
            raise BehaviorFailure("event_outside_execution")
        if name not in self.run.spec.emits:
            raise ValueError(f"Undeclared event {name}")
        data = validate_payload(self.run.spec.emits[name], {} if payload is None else payload)
        self.runtime.triggers.publish(self.run, name, data)
        self.run.events.append(name)

    def output(self, name):
        if name not in self.run.entry.dependencies:
            raise ValueError("Undeclared dependency")
        producer = self.runtime.by_name(name)
        if producer is None or producer.phase not in (Phase.RUNNING, Phase.SUSPENDED):
            raise BehaviorFailure("dependency_failed", name, category=FailureCategory.DEPENDENCY)
        return producer.handler.output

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
