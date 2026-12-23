"""Shared offline fixtures for controller tests."""

from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

import numpy as np

from behavior_controllers.behaviors.detect_objects.tracks import Box
from behavior_controllers.behaviors.helpers.voice.prompt_catalog import PROMPT_SETS
from behavior_controllers.deployment import plan_for, plan_from_profile
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.scheduling.sleep import SleepWindow

PROFILES = Path(__file__).resolve().parents[1] / "profiles"
LAPTOP = PROFILES / "lamp_noodle/laptop.yaml"
RECEIVER = "behavior_controllers.behaviors.helpers.music.spotify.manage_receiver"
MUSIC_WORKER = "behavior_controllers.behaviors.helpers.music.worker.Worker"


@contextmanager
def custom_prompt_set():
    with TemporaryDirectory() as folder:
        path = Path(folder) / "gruff-coach"
        path.mkdir()
        (path / "interaction.md").write_text("Speak gruffly.", encoding="utf8")
        (path / "delegation.md").write_text("Choose one gesture.", encoding="utf8")
        with patch.dict(PROMPT_SETS, {path.name: path}):
            yield path.name


def music_selection(test, runtime, worker=None):
    """Run a real search and simulate a Spotify playback update."""
    if worker is None:
        workers = patch(MUSIC_WORKER)
        worker = workers.start()
        test.addCleanup(workers.stop)
    track = {"id": "abc", "title": "Clouds", "type": "track", "subtitle": "Mira"}
    worker.return_value.read.return_value = ("results", [track])
    search = runtime.start("search_music", {"query": track["title"]})
    test.assertEqual(search["status"], "SUCCESS", search)
    worker.return_value = Mock()
    worker.return_value.read.return_value = ("playing", None)
    return {"source": "selection", "search_id": search["run_id"], "item_id": track["id"]}


def laptop_devices(clock):
    source = MagicMock(spec=["open", "latest_frame", "clock"], clock=clock)
    source.latest_frame.side_effect = lambda: (source.clock(), np.zeros((24, 36, 3), np.uint8))
    speaker = MagicMock(sample_rate=48000, drainable=True)
    speaker.play.return_value.poll.return_value = {"status": "running"}
    speaker.stream.return_value.poll.return_value = {
        "status": "running", "result": {}, "queued_frames": 0, "rendered_frames": 0, "available_frames": 48000,
    }
    microphone = MagicMock(sample_rate=48000)
    block = np.zeros(960, np.float32)
    microphone.latest_block.side_effect = lambda: (clock(), block)
    microphone.read_since.side_effect = lambda cursor: (1, ()) if cursor is None else (cursor + 1, (block,))
    return dict(camera=source, microphone=microphone, speaker=speaker)


def robot_adapter(name, *, clock=monotonic, **options):
    from robot_lamp_sdk import Robot
    from robot_lamp_sdk.adapter import RobotAdapter

    return RobotAdapter(name, robot=Robot(**laptop_devices(clock), clock=clock, **options))


def detector():
    return Mock(detect=lambda frame: [Box("bottle", .3, .4, .2, .2)])


def local_plan(robot="lamp_noodle", names=None, *, clock=monotonic):
    providers = [robot_adapter(robot, clock=clock)]
    if names is None:
        # Keep integration tests independent of local bedtime unless they opt in.
        deployment = replace(profile(LAPTOP), robot=robot, sleep=SleepWindow())
        plan, _ = plan_from_profile(deployment, providers, model=Path(__file__))
    else:
        plan, _ = plan_for(robot, names, providers, model=Path(__file__))
    return plan, detector


class OfflineTestCase(TestCase):
    def setUp(self):
        receiver = patch(RECEIVER)
        receiver.start()
        self.addCleanup(receiver.stop)
        live = patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker")
        self.worker = live.start().return_value
        self.addCleanup(live.stop)
        self.worker.connected.is_set.return_value = True
        self.worker.active.return_value = True


class LaptopTestCase(OfflineTestCase):
    """Run the declared laptop services with simulated time and manual detector updates."""

    def setUp(self):
        super().setUp()
        self.now = 100.
        plan, factory = local_plan(clock=lambda: self.now)
        self.robot = plan.providers["robot"].robot
        self.rt = Runtime(plan, factory, clock=lambda: self.now)
        self.rt.__enter__()
        self.addCleanup(self.rt.close)
        self.voice = self.rt.by_name("voice_session_live")
        self.face = self.rt.by_name("detect_face").handler
        self.objects = self.rt.by_name("detect_objects").handler
        self.face.close()
        self.objects.close()
