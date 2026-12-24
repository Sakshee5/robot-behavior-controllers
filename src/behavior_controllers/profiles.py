"""Read controller profiles and expand their deployment rules."""

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .scheduling.sleep import SleepWindow
from .schema.resources import Interrupt, Loan


@dataclass(frozen=True)
class Reaction:
    source: str
    event: str
    target: str
    policy: str


@dataclass(frozen=True)
class Profile:
    robot: str
    names: tuple[str, ...]
    reactions: tuple[Reaction, ...] = ()
    delegations: tuple[tuple[str, str], ...] = ()
    loans: tuple[Loan, ...] = ()
    interrupts: tuple[Interrupt, ...] = ()
    sleep: SleepWindow = SleepWindow()
    config: str | None = None
    settings: dict[str, dict] = field(default_factory=dict)


def profile_path(path):
    path = Path(path)
    if len(path.parts) == 2 and path.suffix in ("", ".yaml") and not path.is_file():
        path = Path("profiles") / path.with_suffix(".yaml")
    return path


def profile(path):
    path = profile_path(path)
    robot = path.parent.name
    if not re.fullmatch("[a-z][a-z0-9_]*", robot) or path.suffix != ".yaml":
        raise ValueError("Expected <robot_id>/<name>.yaml")
    data = yaml.safe_load(path.read_text(encoding="utf8"))
    if not isinstance(data, dict):
        raise ValueError("Expected a profile mapping with a behaviors list")
    unknown = data.keys() - {"behaviors", "reactions", "delegations", "loans", "interrupts", "sleep", "settings"}
    if unknown:
        raise ValueError(f"Unknown profile fields: {', '.join(sorted(map(str, unknown)))}")
    sleep = SleepWindow.parse(data.get("sleep", {}))
    names = _names(data.get("behaviors"))
    reactions = []
    for rule in _rules(data, "reactions", {"source", "event", "target", "policy"}):
        if not all(isinstance(x, str) and x for x in rule.values()) or rule["policy"] not in ("direct", "autonomy"):
            raise ValueError("Expected named reaction with direct or autonomy policy")
        reactions.append(Reaction(**rule))
    delegations = [
        (rule["source"], target)
        for rule in _rules(data, "delegations", {"source", "targets"})
        for target in _names(rule["targets"])
    ]
    loans = [
        Loan(rule["lender"], borrower, rule.get("background", False))
        for rule in _rules(data, "loans", {"lender", "borrower"}, {"background"})
        for borrower in _names(rule["borrower"], single=True)
    ]
    interrupts = [
        Interrupt(requester, owner, rule.get("automatic", False))
        for rule in _rules(data, "interrupts", {"requester", "owner"}, {"automatic"})
        for requester in _names(rule["requester"], single=True)
        for owner in _names(rule["owner"], single=True)
    ]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate behavior")
    settings = data.get("settings", {})
    if not isinstance(settings, dict) or any(
        name not in names or not isinstance(values, dict) for name, values in settings.items()
    ):
        raise ValueError("Expected settings mapping enabled behaviors to configuration values")
    return Profile(robot, tuple(sorted(names)), reactions=tuple(reactions), delegations=tuple(delegations), loans=tuple(loans),
                   interrupts=tuple(interrupts), sleep=sleep, config=path.stem, settings=settings)


def _rules(data, field, required, optional=frozenset()):
    rules = data.get(field, [])
    if not isinstance(rules, list):
        raise ValueError(f"Invalid {field} list")
    for rule in rules:
        if (not isinstance(rule, dict) or not required <= rule.keys() <= required | optional
                or "source" in rule and not isinstance(rule["source"], str)
                or "lender" in rule and not isinstance(rule["lender"], str)):
            raise ValueError(f"Invalid {field} rule")
        yield rule


def _names(values, *, single=False):
    if single and isinstance(values, str):
        values = [values]
    if not isinstance(values, list) or not values or not all(isinstance(n, str) and n for n in values):
        raise ValueError("Expected a nonempty list of behavior names")
    return values
