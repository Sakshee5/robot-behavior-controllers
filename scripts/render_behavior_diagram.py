"""Export a self-contained behavior explorer without opening device sessions."""

import argparse
import os
import subprocess
import sys
import time
from importlib.util import find_spec
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE = Path("lamp_noodle/laptop")


def export(args):
    from behavior_controllers.__main__ import build, plan_for
    from behavior_controllers.behaviors import CATALOG
    from behavior_controllers.explorer import render
    from behavior_controllers.runtime.dependency_resolver import profile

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
    print(f"Exported {len(plan.entries)} behaviors to {args.output.resolve()}", flush=True)


def snapshot(args):
    roots = [ROOT / "src/behavior_controllers", ROOT / "profiles"]
    if not (args.discover or args.adapter):
        sdk = find_spec("robot_lamp_sdk")
        if sdk and sdk.origin:
            roots.append(Path(sdk.origin).parent / "adapter")
    files = {Path(__file__)}
    if args.model:
        files.add(args.model)
    else:
        files.update((ROOT / "assets/models").glob("*.onnx"))
    if args.profile:
        files.add(args.profile.absolute())
    for root in roots:
        files.update(p for p in root.rglob("*") if p.suffix in {".py", ".yaml", ".html", ".js", ".css", ".md"})
    files.discard(args.output.absolute())
    stamps = {}
    for path in files:
        try:
            stat = path.stat()
        except (FileNotFoundError, PermissionError):
            continue
        stamps[path] = (stat.st_mtime_ns, stat.st_size)
    return stamps


def watch(args):
    print(f"Watching Explorer inputs (PID {os.getpid()}). Press Ctrl+C to stop.", flush=True)
    previous = None
    command = [arg for arg in sys.argv[1:] if arg != "--watch"]
    while True:
        current = snapshot(args)
        if current != previous:
            # Reload declarations in a fresh process, even for same-size edits within one second.
            with TemporaryDirectory() as cache:
                result = subprocess.run([sys.executable, "-B", "-X", f"pycache_prefix={cache}", __file__, *command])
            if result.returncode:
                print("Export failed. Keeping the last successful file and watching for changes.", file=sys.stderr)
            previous = current
        time.sleep(0.75)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("profile", nargs="?", type=Path, help="Limit export to this deployment (default: full catalog)")
    parser.add_argument("--output", type=Path, default=Path("build/behavior-explorer.html"))
    parser.add_argument("--watch", action="store_true", help="Rebuild after source and profile changes")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--discover", action="store_true", help="Use a running adapter instead of the local lamp SDK")
    parser.add_argument("--adapter")
    parser.add_argument("--enable", action="append", default=[], help="Select a named deployment option")
    parser.add_argument("--robot-port", type=int, default=8764)
    args = parser.parse_args()
    if args.watch:
        try:
            watch(args)
        except KeyboardInterrupt:
            pass
    else:
        export(args)


if __name__ == "__main__":
    main()
