"""Export a self-contained behavior explorer without opening device sessions."""

import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile

from behavior_controllers.deployment import build
from behavior_controllers.explorer import render
from behavior_controllers.inspection import export_resolved


def export(args):
    port = args.robot_port if args.discover else None
    plan, _ = build(args.profile, manifest=args.manifest, robot_port=port, model=args.model)
    output = args.output or Path("build") / f"{plan.robot}-explorer.html"
    page = render(plan)
    directory = export_resolved(plan, output.parent / "resolved")
    print(f"Resolved YAML in {directory}")
    output.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(mode="w", encoding="utf8", dir=output.parent, delete=False)
    temporary = Path(file.name)
    try:
        with file:
            file.write(page)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Exported {len(plan.entries)} behaviors to {output.resolve()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("profile", type=Path, help="Deployment name or YAML path")
    parser.add_argument("--output", type=Path, help="HTML destination (default: build/<robot>-explorer.html)")
    parser.add_argument("--model", type=Path)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--discover", action="store_true", help="Use the configured service port for discovery")
    source.add_argument("--manifest", type=Path, help="Override the adjacent .manifest.json file")
    parser.add_argument("--robot-port", type=int, default=8764)
    export(parser.parse_args())


if __name__ == "__main__":
    main()
