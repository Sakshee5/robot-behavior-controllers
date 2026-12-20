"""One outstanding navigation handle per route. Lending never advances the cursor."""

from concurrent.futures import ThreadPoolExecutor

from ...schema.lifecycle import BehaviorFailure
from .places import PlaceCommand, distance
from .speech import render


class Route(PlaceCommand):
    record_departure = True

    def destinations(self):
        return [self.arguments["name"]]

    def prepare(self, arguments):
        super().prepare(arguments)
        if not self.ctx.run.requested:
            raise BehaviorFailure("direct_request_required")
        self.places.observe()
        self.identity = self.places.map_id, self.places.epoch
        self.targets = self.resolve_targets()
        self.index = self.laps = 0
        self.deadline = self.dwell_until = self.remaining = None
        self.lent = False
        self.rounds = 1

    def resolve_targets(self):
        return [self.places.lookup(name) for name in self.destinations()]

    def current(self):
        pose, stationary = self.places.observe()
        if (self.places.map_id, self.places.epoch) != self.identity:
            raise BehaviorFailure("map_changed")
        return pose, stationary

    def start(self):
        self.departure, _ = self.current()

    def reached(self, pose):
        return {"destination": self.targets[-1]["name"], "pose": pose,
                "visited": [item["name"] for item in self.targets], "rounds": self.laps}

    def poll(self):
        if self.lent:
            return
        try:
            result = self.step()
        except Exception as exc:
            cause = {"completed_rounds": self.laps,
                     "completed_stops": [item["name"] for item in self.targets[:self.index]],
                     "failed_stop": self.targets[self.index]["name"]}
            raise BehaviorFailure(getattr(exc, "reason", "navigation_failed"), str(exc), cause=cause,
                                  category=getattr(exc, "category", None)) from exc
        if result is not None and self.record_departure:
            self.places.previous = {"name": "previous", "pose": self.departure}
        return result

    def step(self):
        now = self.ctx.clock()
        pose, stationary = self.current()
        goal = self.targets[self.index]
        if self.dwell_until is None:
            if self.operation is None:
                self.operation = self.ctx.start("navigate_to", goal["pose"])
                self.deadline = now + 300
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
            if distance(pose, goal["pose"]) > self.places.configuration["at_m"]:
                raise BehaviorFailure("arrival_unconfirmed")
            self.operation = None
            self.dwell_until = now + (self.remaining if self.remaining is not None else self.arguments.get("dwell_s", 0))
            self.remaining = None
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


class Previous(Route):
    def resolve_targets(self):
        if not self.places.previous:
            raise BehaviorFailure("no_previous_trip")
        return [self.places.previous]


class Visit(Route):
    def destinations(self):
        return self.arguments["places"]


class Patrol(Visit):
    record_departure = False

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


class Delivery(Route):
    worker = None
    arrival = None

    def destinations(self):
        return [self.arguments["destination"]]

    def step(self):
        if self.arrival is None:
            result = super().step()
            if result is None:
                return
            self.arrival = result
            self.ctx.run.record("arrived")
            self.worker = ThreadPoolExecutor(max_workers=1)
            rate = self.ctx.interface("play_audio")["sample_rate"]
            self.speech = self.worker.submit(render, self.arguments["message"], rate)
            self.deadline = self.ctx.clock() + 75
            return
        pose, stationary = self.current()
        if not stationary or distance(pose, self.targets[0]["pose"]) > self.places.configuration["at_m"]:
            raise BehaviorFailure("arrival_lost")
        if self.ctx.clock() >= self.deadline:
            raise BehaviorFailure("announcement_timeout")
        if self.operation is None:
            if not self.speech.done():
                return
            try:
                samples = self.speech.result()
            except Exception as exc:
                raise BehaviorFailure("announcement_synthesis_failed", f"Arrived, could not generate speech: {exc}") from exc
            try:
                self.operation = self.ctx.start("play_audio", {"samples": samples})
            except BehaviorFailure as exc:
                if exc.reason != "resource_busy":
                    raise
                raise BehaviorFailure("announcement_unavailable", "Arrived, but the speaker was busy. No message played.") from exc
            except Exception as exc:
                raise BehaviorFailure("announcement_unavailable", f"Arrived, could not start playback: {exc}") from exc
            return
        if self.ctx.finished(self.operation):
            self.operation = None
            return {**self.arrival, "played": True}

    def close(self):
        if self.worker:
            self.worker.shutdown(wait=False, cancel_futures=True)
        super().close()
