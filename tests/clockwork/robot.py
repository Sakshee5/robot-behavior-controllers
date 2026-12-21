"""A two-output robot whose operations run until cancelled. Reject any double writer."""

from contextlib import nullcontext

from behavior_adapter import schemas


class Handle:
    def __init__(self, outputs, key):
        self.outputs = outputs
        self.key = key

    def poll(self):
        return {"status": "running" if self.outputs.get(self.key) is self else "cancelled"}

    def cancel(self):
        if self.outputs.get(self.key) is self:
            del self.outputs[self.key]


class Clockwork:
    def __init__(self):
        self.outputs = {}
        self.asleep = False

    def describe(self):
        return {
            "version": 1, "robot_id": "clockwork", "provider": "gears", "rest_control": True,
            "resources": ["key", "bulb"], "streams": {},
            "operations": {
                "turn": {"input": schemas.EMPTY, "output": "motion.v1", "claims": {"key": "write"}},
                "shine": {"input": schemas.EMPTY, "output": "light.v1", "claims": {"bulb": "write"}},
            },
        }

    def open(self):
        return nullcontext(self)

    def start(self, name, arguments):
        key, = self.describe()["operations"][name]["claims"]
        if self.asleep or key in self.outputs:
            raise RuntimeError(f"Cannot start {name} on {key}")
        self.outputs[key] = Handle(self.outputs, key)
        return self.outputs[key]

    def adopt_rest(self):
        return self.asleep

    def set_rest(self, asleep):
        if self.outputs:
            raise RuntimeError("An operation is still running")
        self.asleep = asleep
