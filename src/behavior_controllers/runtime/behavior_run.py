"""Per-invocation state. Active children are owned exclusively by this run."""

from collections import deque
from time import time
from uuid import uuid4

from ..schema.lifecycle import FailureCategory, Outcome, Phase
from .requests import Authority


class BehaviorRun:
    def __init__(self, runtime, entry, arguments, trigger, parent=None):
        self.runtime = runtime
        self.id = uuid4().hex
        self.entry = entry
        self.spec = entry.spec
        self.name = self.spec.name
        self.trigger = trigger
        self.arguments = arguments
        self.parent = parent
        self.root_id = parent.root_id if parent else self.id
        self.depth = parent.depth + 1 if parent else 0
        self.children = {}
        self.child_ids = deque(maxlen=128)
        self.events = deque(maxlen=64)
        self.inbox = deque(maxlen=64)
        self.activities = deque(maxlen=128)
        self.announced = False
        self.cancellation = {}
        self.origin = {}
        self.fields = {}
        self.outcome = self.phase = self.cancel_reason = None
        self.handler = self.key = None
        self.acquired = False
        self.started_writes = set()
        # Pending demand expires after one arbitration pass.
        self.optional_requests = {}
        self.optional_handles = {}
        self.optional_errors = {}
        self.closed = False
        self.paused = False
        self.rest_reason = None
        self.handler_started = False
        self.started_at = runtime.clock()
        self.started_at_unix = time()
        self.transition(Phase.VALIDATING)

    @property
    def authority(self):
        return self.origin["authority"]

    @property
    def suspension_reason(self):
        # Lenders keep their reservation in the loan stack. A voluntarily
        # suspended run has released its entire reservation.
        if self.phase == Phase.SUSPENDED:
            return "loan" if self.acquired else "voluntary"
        return None

    @property
    def live(self):
        """Cancellation or failure can precede the transition to FINALIZING by one tick."""
        return (self.phase in (Phase.RUNNING, Phase.SUSPENDED) and self.outcome is None
                and not self.cancel_reason and not self.closed)

    @property
    def in_exit(self):
        return self.phase in (Phase.FINALIZING, Phase.RECOVERING) or (
            self.parent is not None and self.parent.in_exit
        )

    def close_handler(self):
        self.inbox.clear()
        self.activities.clear()
        if not self.closed:
            self.closed = True
            return self.handler.close()

    def record(self, event):
        elapsed_ms = round((self.runtime.clock() - self.started_at) * 1000)
        self.events.append((event, elapsed_ms))

    def announce(self):
        if not self.spec.launch:
            self.announced = True
            self.runtime.events.activity(self, "started")

    def transition(self, phase):
        if self.phase != phase:
            self.phase = phase
            self.record(phase.value.lower())
            if self.announced and phase in (Phase.RUNNING, Phase.SUSPENDED):
                self.runtime.events.activity(self, "resumed" if phase == Phase.RUNNING else "paused")
            if phase == Phase.TERMINATED and (self.announced or self.child_ids or self.cancel_reason):
                self.runtime.events.activity(self, "ended")

    def cancel(self, reason="cancelled", *, by="controller", authority=Authority.AUTOMATIC):
        if self.phase not in (Phase.FINALIZING, Phase.RECOVERING, Phase.TERMINATED):
            if not self.cancel_reason:
                self.cancel_reason = reason
                self.cancellation = {"cancelled_by": by, "cancel_authority": Authority(authority)}

    def fail(self, exc, category):
        cause = getattr(exc, "cause", None)
        if self.fields:
            cause = dict(self.fields, **({"child": cause} if cause else {}))
        category = getattr(exc, "category", None) or category
        self.outcome = Outcome.FAILED
        default_reason = (
            "execution_failed" if category == FailureCategory.EXECUTION else category.value.lower()
        )
        self.fields = {
            "reason": getattr(exc, "reason", default_reason),
            "category": category,
            "failure_phase": self.phase,
            "detail": str(exc),
        }
        if cause:
            self.fields["cause"] = cause

    def receipt(self):
        return dict(
            robot_id=self.runtime.plan.robot,
            run_id=self.id,
            name=self.name,
            parent_run_id=self.parent.id if self.parent else None,
            root_run_id=self.root_id,
            child_run_ids=list(self.child_ids),
            trigger=self.trigger,
            **self.origin,
            **self.cancellation,
            phase=self.phase,
            **({"suspension_reason": self.suspension_reason} if self.phase == Phase.SUSPENDED else {}),
            resources=self.runtime.resources.for_run(self),
            **({"operation_active": bool(self.optional_handles)}
               if self.phase == Phase.RUNNING and self.entry.resources.optional
               and not self.entry.resources.required_writes() else {}),
            **({"paused": True} if self.paused else {}),
            status=self.outcome if self.phase == Phase.TERMINATED else "RUNNING",
            started_at_unix=self.started_at_unix,
            events=[name for name, _ in self.events],
            event_ms=[ms for _, ms in self.events],
            **(self.fields if self.phase == Phase.TERMINATED else {}),
        )
