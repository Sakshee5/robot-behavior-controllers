"""An isolated behavior catalog and profile for a fictional clockwork robot."""

from dataclasses import replace
from pathlib import Path

from behavior_controllers.deployment import plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import (
    Activation, Behavior, Communication, Concurrency, Execution, Timeouts, launch_service, settings,
)
from behavior_controllers.schema.composition import Call, sequence
from behavior_controllers.schema.dependencies import Dependencies, all_sessions
from behavior_controllers.schema.triggers import CHILD, EXPLICIT, on_event

from template import SPEC
from template.behavior import SHINE, TURN
from template.handler import Template

PROFILE = Path(__file__).with_name("demo.yaml")


def motion(name, ticks):
    """Same handler and checks as wind, with a finite goal and no optional light."""
    return replace(
        SPEC, name=name, description=f"Turn the key for {ticks} ticks by default.",
        execution=Execution(handler=Template), concurrency=Concurrency(),
        configuration=settings(ticks={"type": "integer", "minimum": 1, "default": ticks}),
        dependencies=Dependencies(operations=(TURN,)),
        interface=replace(SPEC.interface, arguments={
            "type": "object", "additionalProperties": False,
            "properties": {"ticks": {"type": "integer", "minimum": 1}},
        }),
    )


class Flash(BehaviorHandler):
    def start(self):
        self.operation = self.ctx.start("shine", {})

    def poll(self):
        return {}


class Bell(BehaviorHandler):
    def poll(self):
        return {"rang": True}


class Signal(BehaviorHandler):
    def poll(self):
        self.ctx.emit("ding")
        return {}


class Display(BehaviorHandler):
    output = None

    def start(self):
        self.output = 0

    def ready(self):
        return self.output is not None

    def close(self):
        self.output = None
        super().close()


class Counter(Display):
    """A launch service can receive observations without starting another run."""

    def poll(self):
        for _ in self.ctx.observations():
            self.output += 1
        if self.ctx.accepting_requests and self.ctx.device_mode == "awake":
            if self.ctx.booting_asleep or self.ctx.sleep.due():
                self.ctx.emit("quiet")


class PowerDown(BehaviorHandler):
    def start(self):
        self.ctx.set_rest_reason("quiet")

    def poll(self):
        if self.ctx.trigger == "event" and not self.ctx.sleep.due():
            return {}


DING = on_event("ding", source="signal")
CATALOG = {spec.name: spec for spec in (
    SPEC, motion("detour", 4), motion("halt", 1),
    Behavior(name="flash", execution=Execution(type="immediate", handler=Flash),
             dependencies=Dependencies(operations=(replace(SHINE, availability="required", acquisition="required"),))),
    Behavior(name="bell", activation=Activation(triggers=(CHILD,)), execution=Execution(type="immediate", handler=Bell)),
    Behavior(name="announce", execution=Execution(composition=sequence(Call("bell"), Call("bell")))),
    Behavior(name="signal", execution=Execution(type="immediate", handler=Signal),
             communication=Communication(emits={"ding": {"type": "object"}})),
    Behavior(name="echo", activation=Activation(triggers=(DING,)), execution=Execution(handler=Bell)),
    launch_service(name="timekeeper", handler=Counter, continue_during_rest=True, timeouts=Timeouts(ready_s=1),
                   communication=Communication(controls_runs=True, emits={"quiet": {"type": "object"}},
                                               listens=(DING,))),
    launch_service(name="display", handler=Display, timeouts=Timeouts(ready_s=1)),
    Behavior(name="power_down", execution=Execution(handler=PowerDown, controls_rest=True),
             activation=Activation(triggers=(EXPLICIT, on_event("quiet", source="timekeeper"))),
             dependencies=Dependencies(checks=(all_sessions("rest_control"),))),
)}


def plan(robot):
    return plan_from_profile(profile(PROFILE), [robot], catalog=CATALOG)[0]
