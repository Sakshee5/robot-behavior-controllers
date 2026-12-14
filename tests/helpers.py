"""Shared offline fixtures for lamp controller tests."""

from dataclasses import replace
from pathlib import Path
from time import monotonic
from unittest.mock import MagicMock, Mock

import numpy as np

from behavior_controllers.behaviors.detect_objects.tracks import Box
from behavior_controllers.deployment import plan_for, plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.scheduling.sleep import SleepWindow

PROFILES = Path(__file__).resolve().parents[1] / "profiles"
LAPTOP = PROFILES / "lamp_noodle/laptop.yaml"


def robot_adapter(name, **options):
    from robot_lamp_sdk import Robot
    from robot_lamp_sdk.adapter import RobotAdapter

    source = MagicMock(spec=["open", "latest_frame", "clock"], clock=monotonic)
    source.latest_frame.side_effect = lambda: (source.clock(), np.zeros((24, 36, 3), np.uint8))
    speaker = MagicMock(sample_rate=48000)
    speaker.play.return_value.poll.return_value = {"status": "running"}
    return RobotAdapter(name, robot=Robot(camera=source, speaker=speaker, **options))


def detector():
    return Mock(detect=lambda frame: [Box("bottle", .3, .4, .2, .2)])


def local_plan(robot="lamp_noodle", names=None):
    providers = [robot_adapter(robot)]
    if names is None:
        # Keep integration tests independent of local bedtime unless they opt in.
        deployment = replace(profile(LAPTOP), robot=robot, sleep=SleepWindow())
        plan, _ = plan_from_profile(deployment, providers, model=Path(__file__))
    else:
        plan, _ = plan_for(robot, names, providers, model=Path(__file__))
    return plan, detector
