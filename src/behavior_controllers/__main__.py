"""Launch a behavior profile with an installed robot adapter."""

import argparse
import json
from pathlib import Path

from .adapters.discovery import connector
from .behaviors import CATALOG
from .behaviors.detect_objects.model import Yolo26n
from .runtime.controller import Runtime
from .runtime.dependency_resolver import profile, resolve
from .runtime.sdk_capability_handler import with_capabilities


def build(path, *, model=None, robot_port=8764, adapter=None):
    robot, names = profile(path)
    connect = connector(adapter)
    providers = connect(robot, robot_port, config=Path(path).stem)
    return plan_for(robot, names, providers, model)


def plan_for(robot, names, providers, model=None):
    names = tuple(names)
    if "detect_objects" in names and model is None:
        model = Path("assets/models/yolo26n.onnx")
        if not model.is_file():
            raise ValueError("Detection needs assets/models/yolo26n.onnx or --model PATH")
    catalog = with_capabilities(CATALOG, providers, names)
    plan = resolve(robot, names, catalog, providers, {"model": lambda check: Path(model).is_file()})
    return plan, lambda: Yolo26n(model)


def main():
    parser = argparse.ArgumentParser(description="Run a robot behavior profile")
    parser.add_argument("command", choices=("check", "ready", "serve"))
    parser.add_argument("profile", type=Path, help="Same robot/config as robot serve, or a YAML path")
    parser.add_argument("--robot-port", type=int, default=8764, help="Local robot service port")
    parser.add_argument("--adapter", help="Installed adapter name (optional when only one is installed)")
    parser.add_argument("--model", type=Path, help="Local YOLO26n ONNX model")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        plan, factory = build(
            args.profile, model=args.model, robot_port=args.robot_port, adapter=args.adapter
        )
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
    except Exception as exc:  # noqa: BLE001 - CLI boundary for external adapter failures
        parser.exit(1, f"FAILED {exc}\n")


if __name__ == "__main__":
    main()
