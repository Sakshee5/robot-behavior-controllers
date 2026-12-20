"""Build a controller execution plan from a profile or a set of behavior names."""

from pathlib import Path

from .adapters.discovery import connector
from .behaviors import CATALOG
from .behaviors.detect_objects.model import Yolo26
from .profiles import Profile, profile
from .runtime.dependency_resolver import resolve

DEFAULT_MODEL = Path("assets/models/yolo26s.onnx")
GPU_MODEL = Path("assets/models/yolo26x.onnx")


def build(path, *, model=None, robot_port=8764, adapter=None):
    deployment = path if isinstance(path, Profile) else profile(path)
    connect = connector(adapter if adapter is not None else deployment.adapter)
    providers = connect(deployment.robot, robot_port, config=deployment.config)
    return plan_from_profile(deployment, providers, model)


def plan_from_profile(deployment: Profile, providers, model=None):
    """Use the same profile settings for live and offline providers."""
    plan, factory = plan_for(
        deployment.robot, deployment.names, providers, model,
        loans=deployment.loans, interrupts=deployment.interrupts, overrides=deployment.overrides,
    )
    plan.config = deployment.config
    plan.sleep = deployment.sleep
    return plan, factory


def plan_for(robot, names, providers, model=None, *, loans=(), interrupts=(), overrides=None):
    names = tuple(names)
    cpu_fallback = None
    if "detect_objects" in names and model is None:
        model = GPU_MODEL if GPU_MODEL.is_file() else DEFAULT_MODEL
        if model == GPU_MODEL and DEFAULT_MODEL.is_file():
            cpu_fallback = DEFAULT_MODEL
        if not model.is_file():
            raise ValueError(f"Detection needs {model.as_posix()} or --model PATH. See README.md for setup.")
    plan = resolve(robot, names, CATALOG, providers, {"model": lambda check: Path(model).is_file()},
                   loans=loans, interrupts=interrupts, overrides=overrides)
    return plan, lambda: Yolo26(model, cpu_fallback=cpu_fallback)
