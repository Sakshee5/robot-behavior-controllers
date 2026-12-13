"""Export a self-contained behavior explorer without opening device sessions."""

import argparse
from pathlib import Path

from behavior_controllers.__main__ import build, plan_for
from behavior_controllers.explorer import render
from behavior_controllers.runtime.dependency_resolver import profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", nargs="?", default="lamp_noodle/laptop", type=Path)
    parser.add_argument("--output", type=Path, default=Path("build/behavior-explorer.html"))
    parser.add_argument("--model", type=Path)
    parser.add_argument("--discover", action="store_true", help="Use a running adapter instead of the local lamp SDK")
    parser.add_argument("--adapter")
    parser.add_argument("--enable", action="append", default=[])
    parser.add_argument("--robot-port", type=int, default=8764)
    args = parser.parse_args()
    if args.discover or args.adapter:
        plan, _ = build(args.profile, adapter=args.adapter, robot_port=args.robot_port, model=args.model, enable=args.enable)
    else:
        from robot_lamp_sdk.adapter import load_profile

        deployment = profile(args.profile, enable=args.enable)
        _, providers = load_profile(f"{deployment.robot}/{args.profile.stem}")
        plan, _ = plan_for(deployment.robot, deployment.names, providers, args.model, loans=deployment.loans,
                           interrupts=deployment.interrupts)
        plan.config = args.profile.stem
    page = render(plan, include_source=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(page, encoding="utf8")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
