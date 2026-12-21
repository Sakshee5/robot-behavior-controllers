"""One outstanding navigation handle per route. Lending never advances the cursor."""

from ...schema.lifecycle import BehaviorFailure
from ..navigate_to.behavior import DRIVE
from .places import PlaceCommand


class Route(PlaceCommand):
    def destinations(self):
        return [self.arguments["name"]]

    def prepare(self, arguments):
        super().prepare(arguments)
        self.places.observe()
        self.identity = self.places.identity
        self.targets = [self.places.lookup(name) for name in self.destinations()]
        self.index = self.laps = 0
        self.deadline = self.dwell_until = self.remaining = None
        self.lent = False
        self.rounds = 1

    def current(self):
        pose, stationary = self.places.observe()
        if self.places.identity != self.identity:
            raise BehaviorFailure("map_changed")
        return pose, stationary

    def reached(self, pose):
        return {"destination": self.targets[-1]["name"], "pose": pose,
                "visited": [item["name"] for item in self.targets], "rounds": self.laps}

    def poll(self):
        if self.lent:
            return
        try:
            return self.step()
        except Exception as exc:
            cause = {"completed_rounds": self.laps,
                     "completed_stops": [item["name"] for item in self.targets[:self.index]],
                     "failed_stop": self.targets[self.index]["name"]}
            raise BehaviorFailure(getattr(exc, "reason", "navigation_failed"), str(exc), cause=cause,
                                  category=getattr(exc, "category", None)) from exc

    def step(self):
        now = self.ctx.clock()
        pose, stationary = self.current()
        goal = self.targets[self.index]
        if self.dwell_until is None:
            if self.operation is None:
                self.operation = self.ctx.start(DRIVE.name, goal["pose"])
                self.deadline = now + self.configuration["leg_timeout_s"]
                self.ctx.run.record(f"leg:{self.laps + 1}:{self.index + 1}")
                return
            if now >= self.deadline:
                raise BehaviorFailure("navigation_timeout")
            if not self.ctx.finished(self.operation):
                return
            # The operation may have completed after the pre-poll observation.
            pose, stationary = self.current()
            if not stationary:
                return
            self.operation = None
            self.dwell_until = now + (self.remaining if self.remaining is not None else self.arguments.get("dwell_s", 0))
            self.remaining = None
        # Recheck each dwell sample, including the one reported in the receipt.
        if not stationary or not self.places.near(pose, goal["pose"]):
            raise BehaviorFailure("arrival_unconfirmed")
        if now < self.dwell_until:
            return
        if self.index + 1 == len(self.targets):
            if self.rounds is not None and self.laps + 1 >= self.rounds:
                self.laps += 1
                return self.reached(pose)
            self.laps += 1
            self.index = 0
        else:
            self.index += 1
        self.dwell_until = None


class Home(Route):
    def destinations(self):
        return ["home"]


class Visit(Route):
    def destinations(self):
        return self.arguments["places"]


class Patrol(Visit):
    def prepare(self, arguments):
        super().prepare(arguments)
        self.rounds = arguments.get("rounds")

    def suspend(self, resources):
        if self.dwell_until is not None:
            self.remaining = max(0, self.dwell_until - self.ctx.clock())
            self.dwell_until = None
        self.stop_operation()
        self.lent = True

    def resume(self, resources):
        # The next tick revalidates localization and replans to the same waypoint.
        self.lent = False
