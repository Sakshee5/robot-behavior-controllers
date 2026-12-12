"""Noodle deployment. All concrete SDK imports stay at the composition boundary."""
import argparse
import json
from pathlib import Path

from hardware_sdk.adapter import CameraAdapter, connect
from robot_lamp_sdk.adapter import LampAdapter

from .behaviors import CATALOG
from .behaviors.detect_objects.behavior import MarkerModel
from .behaviors.detect_objects.model import Yolo26n
from .runtime.controller import Runtime
from .runtime.resolve import profile, resolve


def build(path, device=None, model=None, *, hardware_port=None):
    robot, names = profile(path)
    if robot not in {"lamp_noodle", "lamp_pepper"}:
        raise ValueError(f"No configured deployment for {robot}")
    if hardware_port is not None:
        if device is not None:
            raise ValueError("Choose --hardware-port or --camera")
        hardware = connect(robot, hardware_port)
    else:
        hardware = [CameraAdapter(robot, device=device)]
    if "detect_objects" in names:
        for provider in hardware:
            manifest = provider.describe()
            if "camera.rgb" in manifest["streams"] and not manifest.get("synthetic") and model is None:
                raise ValueError("Specify --model for detection with a physical camera")
    if model is not None and device is None and hardware_port is None:
        raise ValueError("Specify --camera or --hardware-port with --model")
    factory = MarkerModel if model is None else lambda: Yolo26n(model)
    providers = [LampAdapter(robot), *hardware]
    plan = resolve(robot, names, CATALOG, providers,
                   {"model": lambda check: model is None or Path(model).is_file()})
    return plan, factory


def main():
    parser = argparse.ArgumentParser(description="Run a robot behavior profile")
    parser.add_argument("command", choices=("check", "ready", "serve"))
    parser.add_argument("profile", type=Path)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--hardware-port", type=int, help="Connect to this robot's local hardware service")
    source.add_argument("--camera", help="Open a local camera directly by index or realsense-d435")
    parser.add_argument("--model", type=Path, help="Local YOLO26n ONNX model")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        plan, factory = build(args.profile, args.camera, args.model, hardware_port=args.hardware_port)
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
