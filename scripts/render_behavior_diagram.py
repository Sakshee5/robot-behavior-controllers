"""Export a self-contained behavior explorer without opening device sessions."""

import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile

from behavior_controllers.__main__ import build, plan_for
from behavior_controllers.behaviors import CATALOG
from behavior_controllers.explorer import render
from behavior_controllers.runtime.dependency_resolver import profile

DEFAULT_PROFILE = Path("lamp_noodle/laptop")


def export(args):
    target = args.profile or DEFAULT_PROFILE
    if args.discover or args.adapter:
        plan, _ = build(target, adapter=args.adapter, robot_port=args.robot_port, model=args.model, enable=args.enable)
    else:
        from robot_lamp_sdk.adapter import load_profile

        reference = args.profile is None and not args.enable
        deployment = profile(target, enable=args.enable, all_options=reference)
        _, providers = load_profile(f"{deployment.robot}/{target.stem}")
        names = set(deployment.names)
        if reference:
            names.update(CATALOG)
        plan, _ = plan_for(deployment.robot, names, providers, args.model, loans=deployment.loans,
                           interrupts=deployment.interrupts)
        plan.config = f"{target.stem} (full catalog)" if reference else target.stem
    page = render(plan, include_source=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(mode="w", encoding="utf8", dir=args.output.parent, delete=False)
    temporary = Path(file.name)
    try:
        with file:
            file.write(page)
        temporary.replace(args.output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Exported {len(plan.entries)} behaviors to {args.output.resolve()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("profile", nargs="?", type=Path, help="Limit export to this deployment (default: full catalog)")
    parser.add_argument("--output", type=Path, default=Path("build/behavior-explorer.html"))
    parser.add_argument("--model", type=Path)
    parser.add_argument("--discover", action="store_true", help="Use a running adapter instead of the local lamp SDK")
    parser.add_argument("--adapter")
    parser.add_argument("--enable", action="append", default=[], help="Select a named deployment option")
    parser.add_argument("--robot-port", type=int, default=8764)
    export(parser.parse_args())


if __name__ == "__main__":
    main()
