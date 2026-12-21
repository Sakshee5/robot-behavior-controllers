"""Build a controller execution plan from a profile or a set of behavior names."""

from functools import partial
from pathlib import Path

from behavior_adapter import connect, load_manifest

from .behaviors import CATALOG
from .behaviors.detect_objects.model import Yolo26
from .profiles import Profile, profile, profile_path
from .runtime.dependency_resolver import resolve

DEFAULT_MODEL = Path("assets/models/yolo26s.onnx")
GPU_MODEL = Path("assets/models/yolo26x.onnx")


def build(path, *, model=None, robot_port=8764, manifest=None):
    deployment = profile(path)
    if robot_port is None or manifest is not None:
        source = manifest or profile_path(path).with_suffix(".manifest.json")
        providers = load_manifest(source, deployment.robot, deployment.config)
    else:
        providers = connect(deployment.robot, robot_port, config=deployment.config)
    return plan_from_profile(deployment, providers, model)


def plan_from_profile(deployment: Profile, providers, model=None):
    """Use the same profile settings for live and offline providers."""
    plan, factory = plan_for(
        deployment.robot, deployment.names, providers, model,
        delegations=deployment.delegations, loans=deployment.loans, interrupts=deployment.interrupts,
        settings=deployment.settings,
    )
    plan.config = deployment.config
    plan.sleep = deployment.sleep
    return plan, factory


def plan_for(robot, names, providers, model=None, *, delegations=(), loans=(), interrupts=(), settings=None):
    factory = None

    def check_model(check):
        nonlocal factory
        path = model
        cpu_fallback = None
        if path is None:
            path = GPU_MODEL if GPU_MODEL.is_file() else DEFAULT_MODEL
            if path == GPU_MODEL and DEFAULT_MODEL.is_file():
                cpu_fallback = DEFAULT_MODEL
        if not Path(path).is_file():
            raise ValueError(f"{check.name} needs {path} or --model PATH. See README.md for setup.")
        factory = partial(Yolo26, path, cpu_fallback=cpu_fallback)
        return True

    plan = resolve(robot, names, CATALOG, providers, {"model": check_model},
                   delegations=delegations, loans=loans, interrupts=interrupts, settings=settings)
    return plan, factory
