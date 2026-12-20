"""Export a self-contained behavior explorer without opening device sessions."""

import argparse
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile

from behavior_controllers.behaviors import CATALOG
from behavior_controllers.deployment import build
from behavior_controllers.explorer import render
from behavior_controllers.inspection import export_resolved
from behavior_controllers.profiles import profile

CATALOG_PROFILE = Path(__file__).resolve().parents[1] / "profiles" / "catalog.txt"


def export(args):
    deployment = profile(args.profile or CATALOG_PROFILE.read_text(encoding="utf8").strip())
    if args.profile is None and not (args.discover or args.adapter):
        deployment = replace(deployment, names=tuple(sorted(set(deployment.names) | CATALOG.keys())))
    port = args.robot_port if args.discover or args.adapter else None
    plan, _ = build(deployment, adapter=args.adapter, robot_port=port, model=args.model)
    if args.profile is None and port is None:
        plan.config = f"{deployment.config} (full catalog)"
    page = render(plan)
    directory = export_resolved(plan, args.output.parent / "resolved")
    print(f"Resolved YAML in {directory}")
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
    parser.add_argument("--discover", action="store_true", help="Use the configured service port for discovery")
    parser.add_argument("--adapter")
    parser.add_argument("--robot-port", type=int, default=8764)
    export(parser.parse_args())


if __name__ == "__main__":
    main()
