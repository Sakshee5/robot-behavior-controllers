"""Launch a behavior profile with a robot service."""

import argparse
import json
import logging
from contextlib import ExitStack
from functools import cache
from pathlib import Path

from dotenv import load_dotenv

from .deployment import build
from .inspection import export_resolved
from .runtime.controller import Runtime


def main():
    parser = argparse.ArgumentParser(description="Run a robot behavior profile")
    parser.add_argument("command", choices=("check", "export", "ready", "serve"))
    parser.add_argument("profile", type=Path, help="Same robot/config as robot serve, or a YAML path")
    parser.add_argument("--robot-port", type=int, default=8764, help="Local robot service port")
    parser.add_argument("--manifest", type=Path, help="Use an offline provider manifest for check or export")
    parser.add_argument("--model", type=Path, help="Override local YOLO26 ONNX weights (auto: x on CUDA, s on CPU)")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.manifest and args.command in ("serve", "ready"):
        parser.error("Runtime commands require a live service")
    logging.basicConfig(format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("behavior_controllers.behaviors.follow_object").setLevel(logging.INFO)
    logging.getLogger("behavior_controllers.behaviors.detect_objects.model").setLevel(logging.INFO)
    try:
        load_dotenv(Path.cwd() / ".env", override=False, encoding="utf-8-sig")
        plan, factory = build(args.profile, model=args.model, robot_port=args.robot_port, manifest=args.manifest)
        if args.command == "export":
            print(export_resolved(plan, Path("build/resolved")))
            return
        if args.command == "check":
            print(json.dumps(plan.describe(), indent=2))
            return
        if factory is not None:
            # CUDA initialization can block camera workers past their freshness deadline.
            factory = cache(factory)
            factory()
        data_dir = Path.home() / ".behavior_controllers" / plan.robot
        with ExitStack() as stack:
            if args.command == "serve" and "play_music" in plan.entries:
                from .behaviors.helpers.music import provider

                # Keep the receiver alive through cancellation of active runs.
                stack.enter_context(provider.manage_receiver())
            runtime = stack.enter_context(Runtime(plan, factory, data_dir=data_dir))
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
