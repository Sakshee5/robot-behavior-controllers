"""Coordinate independent activity requests on the serialized controller loop."""

from collections import deque
from math import ceil

from ...runtime.handler import BehaviorHandler
from ...schema.lifecycle import BehaviorFailure
from .brain import Brain


class Autonomy(BehaviorHandler):
    def start(self):
        now = self.ctx.clock()
        self.brain = Brain(self.configuration, now)
        self.history = deque(maxlen=6)
        self.sequence = 0
        self.ticket = self.owned = self.stop_reason = None
        self.previous = None
        self.next_choice = now + self.configuration["quiet_s"]
        self.reason = "Observing before choosing an activity"
        self.weights = {}
        self.current = None
        self.snapshot(now)

    def log(self, reason, stimulus=None):
        self.reason = reason
        self.sequence += 1
        self.history.appendleft(dict(id=self.sequence, at=self.ctx.wall_clock(), reason=reason, stimulus=stimulus))

    def snapshot(self, now):
        options = []
        for name, config in self.brain.activities.items():
            weight, state = self.brain.assess(name, now)
            if name == self.current:
                state = "Active"
            elif weight and "stimulus" in config:
                state = "Waiting for " + config["stimulus"].replace("_", " ")
            options.append(dict(name=name, state=state, boredom=round(self.brain.boredom[name], 2),
                                cooldown_s=max(0, ceil(self.brain.cooldown[name] - now))))
        self.output = dict(energy=round(self.brain.energy, 2), activity=self.current,
                           autonomous=bool(self.owned and self.current == self.owned),
                           reason=self.reason, history=list(self.history), options=options,
                           weights=self.weights, remaining_s=(
                               max(0, ceil(self.until - now)) if self.owned else None))

    def update_owned(self, now):
        if self.ticket is None:
            return
        receipt = self.ticket.receipt()
        if not receipt:
            return
        if receipt["status"] != "RUNNING" or receipt.get("reused"):
            reason = (self.stop_reason or receipt.get("detail") or
                      receipt.get("reason", "unavailable").replace("_", " "))
            self.log(f"{self.owned.replace('_', ' ').capitalize()} ended · {reason}")
            self.brain.finish(self.owned, now)
            self.ticket = self.owned = self.stop_reason = None
            self.next_choice = now + self.configuration["quiet_s"]
        elif not self.stop_reason:
            if self.brain.energy <= self.configuration["stop_energy"]:
                self.stop_reason = "low energy"
            elif now >= self.until:
                self.stop_reason = "activity time elapsed"
            if self.stop_reason:
                # Only this service's own ticket can end a task. A manual run
                # with the same behavior name has a different identity.
                self.ctx.cancel_run(receipt["run_id"])

    def blocked(self, now):
        if now - self.ctx.sleep.last_activity < self.configuration["quiet_s"]:
            return "Giving the person time to respond"
        required = self.configuration["ready_state"]
        if required:
            try:
                state = self.ctx.action_state()
            except BehaviorFailure:
                return "Waiting for fresh robot state"
            if any(state.get(key) != value for key, value in required.items()):
                return "Waiting for the robot to be ready"
        return None

    def decide(self, now, stimulus, candidates):
        choice, weights = self.brain.choose(candidates, now)
        self.weights = {name or "rest": round(w, 3) for name, w in weights.items()}
        self.next_choice = now + self.configuration["quiet_s"]
        if not choice:
            reasons = [self.brain.assess(name, now)[1] for name in candidates if not weights[name]]
            if len(reasons) == len(candidates) and len(set(reasons)) == 1:
                self.log(reasons[0], stimulus)
            else:
                self.log("Staying with the current activity" if self.current else "Chose to rest", stimulus)
            return
        if self.ticket:
            # An event can displace an optional exploration run. A committed
            # foreground task is never stopped to pursue a stimulus.
            receipt = self.ticket.receipt()
            if not receipt or not receipt["resources"]["optional_held"]:
                return
            self.stop_reason = "new opportunity"
            self.ctx.cancel_run(receipt["run_id"])
            self.update_owned(now)
            if self.ticket:
                return
        self.owned = choice
        self.until = now + self.brain.duration(choice)
        self.log("Selected " + choice.replace("_", " "), stimulus)
        self.ticket = self.ctx.request(choice, {}, f"activity-{self.sequence}", background=True)

    def poll(self):
        if not self.ctx.can_trigger_actions:
            return
        now = self.ctx.clock()
        observations = list(self.ctx.observations())
        self.brain.advance(now, self.previous)
        self.update_owned(now)
        runs = self.ctx.active_runs()
        # Optional motion may stay registered while a foreground task borrows
        # the body. Count only the activity performing work toward fatigue.
        doing = [r for r in runs if r["phase"] == "RUNNING" and
                 ("write" in r["resources"]["held"].values() or r["resources"]["optional_held"])]
        current = next((r for r in doing if not r["resources"]["optional_held"]), None)
        self.current = current["name"] if current else (doing[0]["name"] if doing else None)
        if (self.previous in self.brain.activities and self.previous != self.current
                and not any(r["name"] == self.previous for r in runs)):
            self.brain.finish(self.previous, now)
            self.next_choice = now + self.configuration["quiet_s"]
        self.previous = self.current
        stimuli = {o.event for o in observations}
        if stimuli or (not runs and not self.ticket and now >= self.next_choice):
            # Simultaneous sightings share one draw rather than competing to
            # start several independent tasks. Never replay a stale stimulus.
            candidates = [name for name, cfg in self.brain.activities.items()
                          if cfg.get("stimulus") in (stimuli or {None})]
            stimulus = ", ".join(sorted(stimuli)) or None
            block = self.blocked(now)
            if runs and (current or not doing):
                block = "Another task is using the robot"
            if block:
                self.reason = block
                if stimulus:
                    self.log(block, stimulus)
                self.next_choice = now + 1
            elif candidates:
                self.decide(now, stimulus, candidates)
            else:
                self.next_choice = now + self.configuration["quiet_s"]
        self.snapshot(now)
