"""Noodle deployment. All concrete SDK imports stay at the composition boundary."""
import argparse
import json
from pathlib import Path

from hardware_sdk.adapter import CameraAdapter
from robot_lamp_sdk.adapter import LampAdapter

from .behaviors import CATALOG
from .behaviors.detect_objects.behavior import MarkerModel
from .behaviors.detect_objects.model import Yolo26n
from .runtime.controller import Runtime
from .runtime.resolve import profile, resolve


def build(path, device=None, model=None):
    robot, names = profile(path)
    if robot not in {"lamp_noodle", "lamp_pepper"}:
        raise ValueError(f"No configured deployment for {robot}")
    if (device is None) != (model is None):
        raise ValueError("Specify --camera and --model together for real detection")
    factory = MarkerModel if model is None else lambda: Yolo26n(model)
    providers = [LampAdapter(robot), CameraAdapter(robot, device=device)]
    plan = resolve(robot, names, CATALOG, providers,
                   {"model": lambda check: model is None or Path(model).is_file()})
    return plan, factory


def main():
    parser = argparse.ArgumentParser(description="Run a robot behavior profile")
    parser.add_argument("command", choices=("check", "ready", "serve"))
    parser.add_argument("profile", type=Path)
    parser.add_argument("--camera", help="Opt into a real camera by index or realsense-d435")
    parser.add_argument("--model", type=Path, help="Local YOLO26n ONNX model")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        plan, factory = build(args.profile, args.camera, args.model)
        if args.command == "check":
            print(json.dumps(plan.describe(), indent=2))
            return
        with Runtime(plan, factory) as runtime:
            print(f"READY {plan.robot} | {', '.join(plan.entries)}", flush=True)
            if args.command == "serve":
                from .api import serve
                serve(runtime, args.port)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        parser.exit(1, f"FAILED {exc}\n")


if __name__ == "__main__":
    main()
