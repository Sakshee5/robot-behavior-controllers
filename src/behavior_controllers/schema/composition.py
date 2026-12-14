"""A condition observes a handler. A step can invoke independently tracked child runs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Condition:
    reason: str
    test: Callable
    after_setup: bool = field(default=False, kw_only=True)


@dataclass(frozen=True)
class Call:
    name: str
    arguments: dict = field(default_factory=dict)
    forward_arguments: bool = False
    optional: bool = False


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
