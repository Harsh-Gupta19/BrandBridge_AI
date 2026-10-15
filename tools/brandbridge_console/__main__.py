"""Launch from the repository root with python -m tools.brandbridge_console."""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="BrandBridge development console")
    parser.add_argument("--check", action="store_true", help="Headless registry/prerequisite check")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if args.check:
        from .registry import facilities, prerequisites

        print(json.dumps([
            {"id": f.id, "section": f.section, "entry_point": f.entry_point,
             "checks": prerequisites(f, root)} for f in facilities()
        ], indent=2))
        return
    try:
        from .ui import launch

        launch(root)
    except ImportError as exc:
        if exc.name in ("tkinter", "_tkinter"):
            parser.exit(1, "Tkinter is missing. See tools/brandbridge_console/README.md.\n")
        raise


if __name__ == "__main__":
    main()
