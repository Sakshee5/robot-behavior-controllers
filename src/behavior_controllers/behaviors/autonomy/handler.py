"""Coordinate independent activity requests on the serialized controller loop."""

from collections import deque
from math import ceil

from behavior_adapter.schemas.validation import validate_payload

from ...runtime.handler import BehaviorHandler
from ...schema.lifecycle import BehaviorFailure
from .brain import Brain


class Autonomy(BehaviorHandler):
    @staticmethod
    def validate_plan(service, plan):
        cfg = service.spec.configuration.values
        activities = cfg["activities"]
        if set(activities) != set(service.delegates) or not service.delegates:
            raise ValueError("Autonomy activities must match its nonempty list of delegated behaviors")
        if cfg["ready_state"] and not plan.state_stream:
            raise ValueError("Autonomy ready_state requires a state stream")
        grouped = set()
        for group, names in cfg["groups"].items():
            if (group not in activities or not set(names) <= plan.entries.keys()
                    or grouped.intersection(names) or set(names).intersection(cfg["groups"])):
                raise ValueError(f"Invalid or overlapping autonomy group {group}")
            grouped.update(names)
        for name, effects in cfg["effects"].items():
            if name not in plan.entries or any(rates.keys() - cfg["drives"].keys() for rates in effects.values()):
                raise ValueError(f"Unknown behavior or drive in autonomy effects for {name}")
        for name, activity in activities.items():
            spec = plan.entries[name].spec
            low, high = activity["duration_s"]
            if low > high or activity["min_energy"] <= cfg["stop_energy"]:
                raise ValueError(f"Invalid autonomy duration or energy thresholds for {name}")
            for key in ("boredom_s", "cooldown_s"):
                if (name in grouped) == (key in activity):
                    raise ValueError(f"Define {key} only on the primary autonomy activity for {name}")
            if (activity.get("drives", {}).keys() | activity.get("priority_at", {}).keys()) - cfg["drives"].keys():
                raise ValueError(f"Unknown autonomy drive for {name}")
            if spec.execution.controls_rest or any(t.kind == "event" for t in spec.activation.triggers):
                raise ValueError(f"Autonomy cannot delegate device rest or directly triggered behavior {name}")
            validate_payload(spec.interface.arguments, {}, defaults=True)

    def __init__(self, context, spec):
        super().__init__(context, spec)
        self.routes = spec.communication.routes

    def start(self):
        now = self.ctx.clock()
        self.brain = Brain(self.configuration, now)
        self.history = deque(maxlen=6)
        self.sequence = 0
        self.ticket = self.owned = self.stop_reason = None
        self.origin = self.authority = self.step = None
        self.waiting = False
        self.next_choice = now + self.configuration["idle_interval_s"]
        self.reason = "Observing before choosing an activity"
        self.weights = {}
        self.selection = None
        self.current = None
        self.snapshot(now)

    def log(self, reason, stimulus=None):
        self.reason = reason
        self.sequence += 1
        self.history.appendleft(dict(id=self.sequence, at=self.ctx.wall_clock(), reason=reason, stimulus=stimulus))

    def snapshot(self, now):
        options = []
        for name in self.brain.activities:
            group = self.brain.group(name)
            weight, state = self.brain.assess(name, now, self.ctx.sleep.last_activity)
            if name == self.current:
                state = "Waiting for resources or posture" if self.waiting else "Active"
            elif weight and name in self.routes:
                state = "Waiting for " + self.routes[name][0].event.replace("_", " ")
            activity = self.brain.activities[name]
            options.append(dict(name=name, state=state, min_energy=activity["min_energy"],
                                priority_at=activity.get("priority_at", {}),
                                events=[t.event for t in self.routes.get(name, ())], boredom=round(self.brain.boredom[group], 2),
                                cooldown_s=max(0, ceil(self.brain.cooldown[group] - now))))
        self.output = dict(
            drives={k: round(v, 2) for k, v in self.brain.drives.items()}, activity=self.current,
            origin=self.origin, authority=self.authority, step=self.step, waiting=self.waiting,
            reason=self.reason, history=list(self.history),
            options=options, weights=self.weights, selection=self.selection,
            next_idle_s=None if self.current or self.ticket else max(0, ceil(self.next_choice - now)),
            remaining_s=max(0, ceil(self.until - now)) if self.owned and self.current == self.owned else None,
            suppressions=[dict(activity=group, by=info["by"], remaining_s=ceil(info["until"] - now))
                          for group, info in self.brain.suppressed.items()],
        )

    def update_owned(self, now):
        if self.ticket is None:
            return
        receipt = self.ticket.receipt()
        if not receipt:
            return
        if receipt["status"] != "RUNNING" or receipt.get("reused"):
            reason = self.stop_reason or receipt.get("detail") or receipt.get("reason", "unavailable")
            outcome = "ended" if receipt.get("status") != "FAILED" else "failed"
            self.log(f"{self.owned.replace('_', ' ').capitalize()} {outcome} · {reason.replace('_', ' ')}")
            self.ticket = self.owned = self.stop_reason = None
            self.next_choice = now + self.configuration["idle_interval_s"]
        elif not self.stop_reason:
            if self.brain.drives["energy"] <= self.configuration["stop_energy"]:
                self.stop_reason = "low energy"
            elif now >= self.until:
                self.stop_reason = "activity time elapsed"
            if self.stop_reason:
                # Only this service's own ticket can end a task. A manual run
                # with the same behavior name has a different identity.
                self.ctx.cancel_run(receipt["run_id"], authority="background", reason=self.stop_reason)

    def blocked(self):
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
        choice, weights, priority = self.brain.choose(candidates, now, self.ctx.sleep.last_activity)
        self.selection = "priority" if priority else "weighted"
        self.weights = {name or "rest": round(w, 3) for name, w in weights.items()}
        self.next_choice = now + self.configuration["idle_interval_s"]
        if not choice:
            reasons = [self.brain.assess(name, now, self.ctx.sleep.last_activity)[1] for name in candidates if not weights[name]]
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
            self.ctx.cancel_run(receipt["run_id"], authority="background", reason=self.stop_reason)
            self.update_owned(now)
            if self.ticket:
                return
        self.owned = choice
        self.until = now + self.brain.duration(choice)
        reason = "Selected " + choice.replace("_", " ")
        if priority:
            limits = self.brain.activities[choice]["priority_at"]
            reason += " · " + ", ".join(f"{k} {self.brain.drives[k]:.0%} ≥ {v:.0%}" for k, v in limits.items())
        self.log(reason, stimulus)
        self.ticket = self.ctx.request(choice, {}, f"activity-{self.sequence}", authority="background")
        self.ctx.emit("activity_selected", {"activity": choice})

    def poll(self):
        if not self.ctx.can_trigger_actions:
            return
        now = self.ctx.clock()
        observations = list(self.ctx.observations())
        for fact in self.ctx.activities():
            self.brain.observe(fact)
            if fact.event == "ended" and fact.run_id == fact.root_id:
                self.next_choice = now + self.configuration["idle_interval_s"]
        self.brain.advance(now)
        self.update_owned(now)
        runs = self.ctx.active_runs()
        # An optional owner can remain registered while someone else moves.
        doing = [r for r in runs if r["phase"] == "RUNNING" and
                 ("write" in r["resources"]["held"].values() or r["resources"]["optional_held"])]
        current = next((r for r in doing if not r["resources"]["optional_held"]), None)
        preparing = next((r for r in runs if r["phase"] == "PREPARING"), None)
        active = current or preparing or next(iter(doing), None) or next(iter(runs), {})
        self.waiting = active.get("operation_active") is False
        self.current = active.get("name")
        self.step = next((self.brain.active[key] for key in active.get("child_run_ids", ())
                          if key in self.brain.active), None)
        self.origin = active.get("origin")
        self.authority = active.get("authority")
        stimuli = {o.event for o in observations}
        if stimuli or (not runs and not self.ticket and now >= self.next_choice):
            # Simultaneous sightings share one draw rather than competing to
            # start several independent tasks. Never replay a stale stimulus.
            if observations:
                candidates = [name for name, selectors in self.routes.items()
                              if any(obs.matches(t) for obs in observations for t in selectors)]
            else:
                candidates = [name for name in self.brain.activities if name not in self.routes]
            stimulus = ", ".join(sorted(stimuli)) or None
            block = self.blocked()
            if runs and (current or not doing):
                block = "Another task is using the robot"
            if block:
                self.reason = block
                self.weights = {}
                self.selection = None
                if stimulus:
                    self.log(block, stimulus)
                self.next_choice = now + 1
            elif candidates:
                self.decide(now, stimulus, candidates)
            else:
                self.next_choice = now + self.configuration["idle_interval_s"]
        self.snapshot(now)
