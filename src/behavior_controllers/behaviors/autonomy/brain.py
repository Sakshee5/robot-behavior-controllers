"""Time-based motivation and weighted choices. No device or controller access."""

from collections import Counter
from random import Random


def bounded(value):
    return min(1.0, max(0.0, value))


class Brain:
    def __init__(self, config, now, rng=None):
        self.config = config
        self.activities = config["activities"]
        self.drives = {key: spec["initial"] for key, spec in config["drives"].items()}
        self.groups = {name: group for group, names in config["groups"].items() for name in names}
        self.boredom = dict.fromkeys(map(self.group, self.activities), 0.0)
        self.cooldown = dict.fromkeys(self.boredom, now)
        self.suppressed = {}
        self.active = {}
        self.last = now
        self.rng = rng or Random()

    def group(self, name):
        return self.groups.get(name, name)

    def apply(self, effects, dt=1):
        for key, rate in effects.items():
            self.drives[key] = bounded(self.drives[key] + rate * dt)

    def advance(self, now):
        dt = max(0, now - self.last)
        self.last += dt
        rates = Counter()
        for name in self.active.values():
            rates.update(self.config["effects"].get(name, {}).get("while_running", {}))
        for key, drive in self.config["drives"].items():
            # Recover only when nothing is consuming this drive. Concurrent
            # actions add their rates before clamping, independent of tick rate.
            if key not in rates:
                rates[key] = drive["recovery"]
        self.apply(rates, dt)
        busy = {self.group(name) for name in self.active.values()}
        for group, value in self.boredom.items():
            if group in busy:
                self.boredom[group] = bounded(value + dt / self.activities[group]["boredom_s"])
            else:
                self.boredom[group] = bounded(value - dt / self.config["forget_s"])
        self.suppressed = {g: info for g, info in self.suppressed.items() if info["until"] > now}

    def observe(self, fact):
        self.advance(fact.at)
        name, group = fact.name, self.group(fact.name)
        effects = self.config["effects"].get(name, {})
        if fact.event in ("started", "resumed"):
            self.active[fact.run_id] = name
            if fact.event == "started":
                self.apply(effects.get("on_start", {}))
                if fact.authority == "explicit":
                    self.suppressed.pop(group, None)
            return
        self.active.pop(fact.run_id, None)
        if fact.event != "ended":
            return
        key = {"SUCCESS": "on_success", "FAILED": "on_failure", "CANCELLED": "on_cancel"}[fact.status]
        self.apply(effects.get(key, {}))
        if fact.run_id != fact.root_id or group not in self.cooldown:
            return
        if fact.reason == "cancelled" and fact.cancel_authority == "explicit":
            self.suppressed[group] = dict(until=fact.at + self.config["human_cancel_cooldown_s"],
                                          by=fact.cancelled_by)
        if fact.reason not in ("interrupted", "replaced"):
            self.finish(name, fact.at)

    def finish(self, name, now):
        group = self.group(name)
        self.cooldown[group] = now + self.activities[group]["cooldown_s"]

    def assess(self, name, now, last_activity=float("-inf")):
        activity = self.activities[name]
        group = self.group(name)
        if group in self.suppressed and self.suppressed[group]["until"] > now:
            return 0, "Stopped by a person"
        if self.cooldown[group] > now:
            return 0, "Cooling down"
        if self.drives["energy"] < activity["min_energy"]:
            return 0, "Low energy"
        remaining = activity.get("quiet_s", 0) - (now - last_activity)
        if remaining > 0:
            return 0, "Waiting for quiet"
        weight = activity["weight"] * self.drives["energy"] * (1 - self.boredom[group])
        for drive, factor in activity.get("drives", {}).items():
            value = self.drives[drive]
            weight *= (value if factor > 0 else 1 - value) ** abs(factor)
        return weight, "Eligible" if weight else "Low interest"

    def choose(self, candidates, now, last_activity):
        weights = {name: self.assess(name, now, last_activity)[0] for name in candidates}
        # Thresholds only promote eligible candidates in the current decision.
        # They never manufacture a detector event or bypass a human stop.
        priority = []
        for name, weight in weights.items():
            limits = self.activities[name].get("priority_at")
            if weight and limits and all(self.drives[k] >= minimum for k, minimum in limits.items()):
                priority.append(name)
        if priority:
            return max(priority, key=weights.get), weights, True
        weights[None] = 0.25 + (1 - self.drives["energy"]) * 0.75
        return self.rng.choices(list(weights), weights=list(weights.values()))[0], weights, False

    def duration(self, name):
        low, high = self.activities[name]["duration_s"]
        return self.rng.uniform(low, high) * (1 - 0.7 * self.boredom[self.group(name)])
