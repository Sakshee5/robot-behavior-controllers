"""Access to declared streams, operations, producer outputs and events."""

from copy import deepcopy
from dataclasses import replace

from behavior_adapter.schemas.validation import validate_payload

from ..schema.lifecycle import BehaviorFailure, FailureCategory, Phase
from . import lifecycle


class BehaviorContext:
    def __init__(self, runtime, run):
        self.runtime = runtime
        self.run = run
        self.clock = runtime.clock
        self.wall_clock = runtime.wall_clock
        self.data_dir = runtime.data_dir
        self.profile_name = runtime.plan.config
        self.name = run.spec.name
        self.trigger = run.trigger
        self.authority = run.authority
        self.trigger_event = run.origin.get("trigger_event")
        self.model_factory = runtime.model_factory
        self.results = {}
        for argument, producer in run.spec.dependencies.results.items():
            if argument not in run.arguments:
                continue
            receipt = runtime.history.get(run.arguments[argument])
            if not receipt or receipt["name"] != producer or receipt["status"] != "SUCCESS":
                raise BehaviorFailure("result_unavailable", f"{argument} requires a successful {producer} run",
                                      category=FailureCategory.DEPENDENCY)
            self.results[argument] = deepcopy(receipt["result"])

    @property
    def accepting_requests(self):
        """Controller availability, including when only wake is allowed."""
        return self.runtime.ready

    @property
    def can_trigger_actions(self):
        """Whether the lifecycle permits new independent actions right now."""
        return self.runtime.can_trigger_actions

    @property
    def closing(self):
        return self.runtime.closing

    @property
    def device_mode(self):
        return self.runtime.rest.mode

    @property
    def booting_asleep(self):
        return self.runtime.rest.booting_asleep

    def set_rest_reason(self, reason):
        if not self.run.spec.execution.controls_rest:
            raise BehaviorFailure("not_rest_controller")
        self.run.rest_reason = reason

    @property
    def sleep(self):
        return self.runtime.sleep

    def record(self, event):
        self.run.record(event)

    def notify(self, payload):
        self.runtime.notices.append(deepcopy(payload))
        del self.runtime.notices[:-16]

    def event_pending(self, event):
        return self.runtime.events.pending(event)

    def event_source(self, observation):
        """Return the declaration only while the observed source is still running."""
        source = self.runtime.active.get(observation.source_run_id)
        if source and not source.cancel_reason and not source.paused and source.phase == Phase.RUNNING:
            return source.spec
        return None

    def active_arguments(self, name):
        run = self.runtime.by_name(name)
        return deepcopy(run.arguments) if run else None

    def _require_operator(self):
        if not self.run.spec.communication.controls_runs or not self.runtime.requests.active(self.run):
            raise ValueError("Expected an active service with run control")

    def active_runs(self):
        """Inspect independent tasks without exposing controller-owned run objects."""
        self._require_operator()
        return [run.receipt() for run in self.runtime.active.values() if not run.spec.launch and not run.parent]

    def action_state(self):
        """Read the same telemetry used to admit foreground actions."""
        self._require_operator()
        return self.runtime._read_state()

    def get_run(self, run_id):
        self._require_operator()
        try:
            receipt = self.runtime.get(run_id)
        except KeyError:
            raise ValueError("Unknown run ID") from None
        if receipt["parent_run_id"] or self.runtime.plan.entries[receipt["name"]].spec.launch:
            raise ValueError("Choose an independent task")
        return deepcopy(receipt)

    def cancel_run(self, run_id, *, authority="automatic", reason="cancelled"):
        receipt = self.get_run(run_id)
        if receipt["phase"] == Phase.TERMINATED:
            return receipt
        return deepcopy(self.runtime.cancel(run_id, by=self.name, authority=authority, reason=reason))

    def activities(self):
        """Read all new run transitions, including actions that finished between polls."""
        self._require_operator()
        while self.run.activities:
            yield self.run.activities.popleft()

    def observations(self):
        while self.run.inbox:
            yield self.run.inbox.popleft()

    def _required_outputs(self, behavior):
        entry = self.runtime.plan.entries.get(behavior)
        if entry is None:
            return ()
        return entry.resources.required_writes()

    def stationary_period(self, name):
        """Return the current stationary interval for a stream mounted on a moving resource."""
        resource = self.interface(name)["motion_resource"]
        return self.runtime.resources.free_period(resource)

    def free_period_for(self, behavior):
        """Return the uninterrupted interval when all required outputs were free."""
        periods = [self.runtime.resources.free_period(key) for key in self._required_outputs(behavior)]
        if not periods or None in periods:
            return None
        # A release on any output invalidates pending events, even within the same tick.
        latest = max(periods, key=lambda period: period.since)
        return replace(latest, generation=sum(p.generation for p in periods))

    def outputs_free(self):
        """Check the calling behavior's required writes before it acquires them."""
        return all(self.runtime.resources.free_period(key) is not None
                   for key in self.run.entry.resources.required_writes())

    def foreground_busy_for(self, behavior):
        """Check required outputs without counting optional or yielding work."""
        return any(self.runtime.resources.foreground_busy(key) for key in self._required_outputs(behavior))

    def commands(self):
        return self.runtime.requests.commands(self.run)

    def request(self, name, arguments, call_id, *, authority="automatic"):
        """Background tasks yield to explicit requests and cannot claim user privileges."""
        return self.runtime.requests.submit(self.run, name, arguments, call_id, authority=authority)

    def available(self, name):
        """Whether a declared operation or stream has a compatible provider."""
        return name in self.run.entry.bindings

    def interface(self, name):
        manifest = self.runtime.plan.manifests[self.run.entry.bindings[name].provider]
        return manifest["streams"].get(name) or manifest["operations"][name]

    def _stream_session(self, name):
        binding = self.run.entry.bindings[name]
        for key, mode in binding.claims.items():
            if not self.runtime.resources.permits(self.run, key, mode):
                raise BehaviorFailure("claim_missing", key, category=FailureCategory.RESOURCE)
        return self.runtime.sessions[binding.provider]

    def read_since(self, name, cursor):
        return self._stream_session(name).read_since(name, cursor)

    def emit(self, name, payload=None, *, observed_at=None):
        if self.run.phase not in (Phase.RUNNING, Phase.SUSPENDED):
            raise BehaviorFailure("event_outside_execution")
        if name not in self.run.spec.communication.emits:
            raise ValueError(f"Undeclared event {name}")
        data = validate_payload(self.run.spec.communication.emits[name], {} if payload is None else payload)
        self.runtime.events.publish(self.run, name, data, observed_at)
        self.run.record(name)

    def output(self, name):
        if name not in self.run.entry.services:
            raise ValueError("Undeclared dependency")
        return self.runtime.ready_producer(name).output

    def latest(self, name):
        return self._stream_session(name).latest(name)

    @property
    def lent_resources(self) -> frozenset[str]:
        """Snapshot of this run's committed loans, excluding transfers in preparation."""
        return self.runtime.resources.lent_resources(self.run)

    @property
    def suspension_reason(self):
        """Voluntary suspension releases the full reservation. A loan does not."""
        return self.run.suspension_reason

    def suspend(self):
        """Release this root's resources after checkpointing any handler-specific work."""
        lifecycle.suspend(self.run)

    def resume(self):
        """Attempt to acquire this root's current requirements before restarting work."""
        lifecycle.resume(self.run)

    def optional_error(self, name):
        """Return the last optional operation failure until stop_optional resets it."""
        return self.run.optional_errors.get(name)

    def has_optional(self, name):
        """Whether this run currently holds the entire optional operation."""
        return name in self.run.optional_handles

    def _check_operation(self, name, *, optional):
        if self.run.phase not in (Phase.RUNNING, Phase.SUSPENDED) or not self.run.acquired:
            raise BehaviorFailure("operation_outside_execution")
        if self.runtime.resources.transferring:
            raise BehaviorFailure("resource_transfer", category=FailureCategory.RESOURCE)
        if not self.available(name):
            for operation in self.run.spec.dependencies.operations:
                if operation.name == name and operation.availability == "optional":
                    if optional and operation.acquisition == "optional":
                        return
                    raise BehaviorFailure("operation_unavailable", name, category=FailureCategory.DEPENDENCY)
        if optional != (name in self.run.entry.resources.optional):
            reason = "not_optional" if optional else "optional_operation"
            raise BehaviorFailure(reason, category=FailureCategory.RESOURCE)

    def try_start(self, name, arguments):
        """Return an active handle, or request one attempt after foreground work."""
        self._check_operation(name, optional=True)
        if not self.available(name):
            return None
        if not self.has_optional(name) and name not in self.run.optional_errors:
            self.run.optional_requests[name] = deepcopy(arguments)
        return self.run.optional_handles.get(name)

    def stop_optional(self, name):
        """Withdraw demand, stop a running effect and clear its failure, if any."""
        self._check_operation(name, optional=True)
        self.run.optional_requests.pop(name, None)
        if self.has_optional(name):
            self.runtime.resources.stop_optional(self.run, name)
        self.run.optional_errors.pop(name, None)

    def start(self, name, arguments):
        self._check_operation(name, optional=False)
        if self.runtime.fault and not self.run.in_exit:
            raise BehaviorFailure("controller_fault", self.runtime.fault, category=FailureCategory.DEPENDENCY)
        binding = self.run.entry.bindings[name]
        key, claims = binding.provider, binding.claims
        for resource, mode in claims.items():
            if resource in self.runtime.resources.unsafe_outputs:
                raise BehaviorFailure("unsafe_output", resource, category=FailureCategory.RESOURCE)
            if not self.runtime.resources.permits(self.run, resource, mode):
                raise BehaviorFailure("claim_missing", resource, category=FailureCategory.RESOURCE)
        handle = self.runtime.sessions[key].start(name, arguments)
        self.run.started_writes.update(r for r, mode in claims.items() if mode == "write")
        return handle

    @staticmethod
    def finished(handle):
        status = handle.poll()["status"]
        if status not in ("running", "completed"):
            raise BehaviorFailure("execution_failed", status)
        return status == "completed"
