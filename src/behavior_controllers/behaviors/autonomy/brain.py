"""Time-based motivation and weighted choices. No device or controller access."""

from random import Random


class Brain:
    def __init__(self, config, now, rng=None):
        self.config = config
        self.activities = config["activities"]
        self.energy = config["initial_energy"]
        self.boredom = dict.fromkeys(self.activities, 0.0)
        self.cooldown = dict.fromkeys(self.activities, now)
        self.last = now
        self.rng = rng or Random()

    def advance(self, now, performing=None):
        dt = max(0, now - self.last)
        self.last = now
        if performing in self.activities:
            self.energy = max(0, self.energy - dt / self.activities[performing]["drain_s"])
        else:
            self.energy = min(1, self.energy + dt / self.config["recovery_s"])
        for name, activity in self.activities.items():
            if name == performing:
                self.boredom[name] = min(1, self.boredom[name] + dt / activity["boredom_s"])
            else:
                self.boredom[name] = max(0, self.boredom[name] - dt / self.config["forget_s"])

    def finish(self, name, now):
        self.cooldown[name] = now + self.activities[name]["cooldown_s"]

    def assess(self, name, now):
        activity = self.activities[name]
        if self.cooldown[name] > now:
            return 0, "Cooling down"
        if self.energy < activity["min_energy"]:
            return 0, "Low energy"
        weight = activity["weight"] * self.energy * (1 - self.boredom[name])
        return weight, "Eligible" if weight else "Bored"

    def choose(self, candidates, now):
        # Include doing nothing even when an opportunity is available.
        weights = {name: self.assess(name, now)[0] for name in candidates}
        weights[None] = 0.25 + (1 - self.energy) * 0.75
        choice = self.rng.choices(list(weights), weights=list(weights.values()))[0]
        return choice, weights

    def duration(self, name):
        low, high = self.activities[name]["duration_s"]
        return self.rng.uniform(low, high) * (1 - 0.7 * self.boredom[name])
