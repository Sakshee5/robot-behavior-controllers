"""Verify Microduck profile resolution without the simulator or a running server."""

from contextlib import nullcontext
from importlib.util import find_spec
from time import monotonic
from unittest import TestCase, skipUnless
from unittest.mock import Mock

from behavior_adapter import schemas
from behavior_controllers.deployment import build
from behavior_controllers.schema.dependencies import operation, stream

from helpers import PROFILES
from test_adapter_contract import ProviderContract


class MicroduckTests(TestCase):
    def test_sim_motion_and_interrupts(self):
        plan, factory = build(PROFILES / "microduck/sim.yaml", robot_port=None)
        self.assertIsNone(factory)
        self.assertEqual(plan.state_stream, ("duck", "duck.state"))
        entries = plan.entries
        self.assertEqual(entries["walk"].resources.required, {"duck.legs": "write"})
        self.assertEqual(entries["acknowledge"].resources.required, {"duck.head": "write"})
        for name in ("sit", "stand", "neutral"):
            self.assertEqual(entries[name].resources.required,
                             {"duck.head": "write", "duck.legs": "write"})
        self.assertEqual(set(entries["neutral"].resources.interrupts),
                         {"walk", "spin", "acknowledge", "curious", "excited", "shy"})

    def test_walk_form_uses_sim_limits(self):
        plan, _ = build(PROFILES / "microduck/sim.yaml", robot_port=None)
        schema = plan.entries["walk"].spec.interface.arguments
        self.assertEqual(schemas.validate_payload(schema, {}, defaults=True),
                         {"direction": "forward", "duration_s": 3})
        for invalid in ({"direction": "sideways"}, {"duration_s": 9}, {"speed": 2}):
            with self.assertRaises(ValueError):
                schemas.validate_payload(schema, invalid)


@skipUnless(find_spec("microduck_adapter"), "Requires the Microduck adapter")
class DuckContractTests(ProviderContract, TestCase):
    robot_id = "microduck"
    sensor = stream("duck.state", "microduck-state.v1")
    command = operation("walk", input="walk.v1", output=schemas.PLAYBACK, access="write")
    arguments = {"duration_s": 8}

    def make_provider(self):
        from microduck_adapter.provider import DuckProvider

        robot = Mock()
        robot.latest.return_value = monotonic(), {
            "policy": "walk", "head": [0] * 4, "move": {}, "odom": {}, "loop": {},
            "safety": {"fallen": False, "limp": False, "picked_up": False},
        }
        return DuckProvider(connection=lambda: nullcontext(robot))

    def test_inventory_matches_offline_profile(self):
        plan, _ = build(PROFILES / "microduck/sim.yaml", robot_port=None)
        self.assertEqual(plan.manifests["duck"], self.make_provider().describe())
