"""Execution progress, outcome and controller health are independent."""

from enum import Enum


class Phase(str, Enum):
    VALIDATING = "VALIDATING"
    ACQUIRING = "ACQUIRING"
    PREPARING = "PREPARING"
    RUNNING = "RUNNING"
    SUSPENDED = "SUSPENDED"
    FINALIZING = "FINALIZING"
    RECOVERING = "RECOVERING"
    TERMINATED = "TERMINATED"


class Outcome(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class Health(str, Enum):
    READY = "READY"
    DEGRADED = "DEGRADED"
    FAULTED = "FAULTED"
    ASSISTANCE_REQUIRED = "ASSISTANCE_REQUIRED"


class FailureCategory(str, Enum):
    VALIDATION = "VALIDATION_FAILURE"
    RESOURCE = "RESOURCE_FAILURE"
    DEPENDENCY = "DEPENDENCY_FAILURE"
    PRECONDITION = "PRECONDITION_FAILURE"
    EXECUTION = "EXECUTION_FAILURE"
    INVARIANT = "INVARIANT_FAILURE"
    POSTCONDITION = "POSTCONDITION_FAILURE"
    CLEANUP = "CLEANUP_FAILURE"
    RECOVERY = "RECOVERY_FAILURE"
    TIMEOUT = "TIMEOUT"


class BehaviorFailure(Exception):
    def __init__(self, reason, detail=None, *, category=None, cause=None):
        super().__init__(detail or reason)
        self.reason = reason
        self.category = category
        self.cause = cause
