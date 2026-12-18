"""A condition observes a handler. A step can invoke independently tracked child runs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Condition:
    reason: str
    test: Callable
    check_at: tuple[str, ...] | None = field(default=None, kw_only=True)
    on: tuple[str, ...] | None = field(default=None, kw_only=True)

    @property
    def checkpoints(self):
        return ("validation",) if self.check_at is None else self.check_at

    @property
    def outcomes(self):
        return ("success", "failure", "cancellation") if self.on is None else self.on


@dataclass(frozen=True)
class ResultRef:
    """Use a prior call's object or one of its fields as an argument."""

    source: str
    path: tuple[str | int, ...] = ()


@dataclass(frozen=True)
class Call:
    name: str
    arguments: dict = field(default_factory=dict)
    forward_arguments: bool = field(default=False, kw_only=True)
    on_failure: str = field(default="fail", kw_only=True)
    save_as: str | None = field(default=None, kw_only=True)
    inputs: dict[str, ResultRef] = field(default_factory=dict, kw_only=True)


@dataclass(frozen=True)
class Group:
    kind: str
    steps: tuple[Call | Group, ...]
    condition: Condition | None = None
    limit: int = 1


Step = Call | Group


def sequence(*steps):
    return Group("sequence", steps)


def parallel(*steps):
    return Group("parallel", steps)


def race(*steps):
    return Group("race", steps)


def fallback(*steps):
    return Group("fallback", steps)


def when(condition, step):
    return Group("when", (step,), condition)


def retry(step, *, attempts):
    return Group("retry", (step,), limit=attempts)


def loop(step, *, while_true, limit):
    return Group("loop", (step,), while_true, limit)
