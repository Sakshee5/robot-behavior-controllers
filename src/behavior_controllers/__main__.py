"""Launch a behavior profile with an installed robot adapter."""

import argparse
import json
import logging
from pathlib import Path

from .adapters.discovery import connector
from .behaviors import CATALOG
from .behaviors.detect_objects.model import Yolo26
from .runtime.controller import Runtime
from .runtime.dependency_resolver import profile, resolve

DEFAULT_MODEL = Path("assets/models/yolo26s.onnx")


def build(path, *, model=None, robot_port=8764, adapter=None, enable=()):
    deployment = profile(path, enable=enable)
    connect = connector(adapter)
    providers = connect(deployment.robot, robot_port, config=Path(path).stem)
    plan, factory = plan_for(deployment.robot, deployment.names, providers, model, loans=deployment.loans,
                             interrupts=deployment.interrupts)
    plan.config = Path(path).stem
    plan.sleep = deployment.sleep
    return plan, factory


def plan_for(robot, names, providers, model=None, *, loans=(), interrupts=()):
    names = tuple(names)
    if "detect_objects" in names and model is None:
        model = DEFAULT_MODEL
        if not model.is_file():
            raise ValueError(f"Detection needs {model.as_posix()} or --model PATH. See README.md for setup.")
    plan = resolve(robot, names, CATALOG, providers, {"model": lambda check: Path(model).is_file()},
                   loans=loans, interrupts=interrupts)
    return plan, lambda: Yolo26(model)


def main():
    parser = argparse.ArgumentParser(description="Run a robot behavior profile")
    parser.add_argument("command", choices=("check", "ready", "serve"))
    parser.add_argument("profile", type=Path, help="Same robot/config as robot serve, or a YAML path")
    parser.add_argument("--robot-port", type=int, default=8764, help="Local robot service port")
    parser.add_argument("--adapter", help="Installed adapter name (optional when only one is installed)")
    parser.add_argument("--model", type=Path, help=f"Local YOLO26 ONNX model (default: {DEFAULT_MODEL.as_posix()})")
    parser.add_argument("--enable", action="append", default=[], help="Enable a named profile option")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    logging.basicConfig(format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("behavior_controllers.behaviors.follow_object").setLevel(logging.INFO)
    try:
        plan, factory = build(
            args.profile, model=args.model, robot_port=args.robot_port, adapter=args.adapter, enable=args.enable
        )
        if args.command == "check":
            print(json.dumps(plan.describe(), indent=2))
            return
        reminders = Path.home() / ".behavior_controllers" / plan.robot / f"{plan.config}.reminders.json"
        with Runtime(plan, factory, reminder_path=reminders) as runtime:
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
