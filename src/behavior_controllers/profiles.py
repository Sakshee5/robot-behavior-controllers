"""Read controller profiles and expand their enabled options and resource rules."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from .scheduling.sleep import SleepWindow
from .schema.resources import Interrupt, Loan


@dataclass(frozen=True)
class Profile:
    robot: str
    names: tuple[str, ...]
    loans: tuple[Loan, ...] = ()
    interrupts: tuple[Interrupt, ...] = ()
    sleep: SleepWindow = SleepWindow()
    config: str | None = None


def profile(path, *, enable=(), all_options=False):
    path = Path(path)
    if len(path.parts) == 2 and path.suffix in ("", ".yaml") and not path.is_file():
        path = Path("profiles") / path.with_suffix(".yaml")
    robot = path.parent.name
    if not re.fullmatch("[a-z][a-z0-9_]*", robot) or path.suffix != ".yaml":
        raise ValueError("Expected <robot_id>/<name>.yaml")
    data = yaml.safe_load(path.read_text(encoding="utf8"))
    if isinstance(data, list):
        data = {"behaviors": data}
    if not isinstance(data, dict):
        raise ValueError("Expected a behavior profile")
    sleep = SleepWindow.parse(data.pop("sleep", {}))
    options = data.pop("options", {})
    if not isinstance(options, dict) or set(enable) - options.keys():
        raise ValueError("Unknown profile option")
    if all_options:
        enable = options.keys()
    names, loans, interrupts = [], [], []
    for group in [data, *(options[key] for key in enable)]:
        if not isinstance(group, dict) or set(group) - {"behaviors", "loans", "interrupts"}:
            raise ValueError("Expected behaviors, loans and interrupts")
        names.extend(_names(group.get("behaviors")))
        for rule in _rules(group, "loans", {"lender", "borrower"}):
            for borrower in _names(rule["borrower"], single=True):
                loans.append(Loan(rule["lender"], borrower))
        for rule in _rules(group, "interrupts", {"requester", "owner"}, {"automatic"}):
            for requester in _names(rule["requester"], single=True):
                for owner in _names(rule["owner"], single=True):
                    interrupts.append(Interrupt(requester, owner, rule.get("automatic", False)))
    if len(names) != len(set(names)):
        raise ValueError("Duplicate behavior")
    if sleep.enabled and not {"scheduler", "rest"} <= set(names):
        raise ValueError("Scheduled sleep requires scheduler and rest")
    return Profile(robot, tuple(sorted(names)), tuple(loans), tuple(interrupts), sleep, path.stem)


def _rules(group, field, required, optional=frozenset()):
    rules = group.get(field, [])
    if not isinstance(rules, list):
        raise ValueError(f"Invalid {field} list")
    for rule in rules:
        if (not isinstance(rule, dict) or not required <= rule.keys() <= required | optional
                or "lender" in rule and not isinstance(rule["lender"], str)):
            raise ValueError(f"Invalid {field} rule")
        yield rule


def _names(values, *, single=False):
    if single and isinstance(values, str):
        values = [values]
    if not isinstance(values, list) or not values or not all(isinstance(n, str) and n for n in values):
        raise ValueError("Expected a nonempty list of behavior names")
    return values
