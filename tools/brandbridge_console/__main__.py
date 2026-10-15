"""Launch from the repository root with python -m tools.brandbridge_console."""

import argparse
import json
from pathlib import Path


def main() -> None:
    """Launch the two-workspace console and retain focused CORE/all-tools entry points."""
    parser = argparse.ArgumentParser(description="BrandBridge development console")
    parser.add_argument("--check", action="store_true", help="Headless registry/prerequisite check")
    parser.add_argument("--core",action="store_true",help="Open the preserved console with CORE facilities only")
    parser.add_argument("--advanced",action="store_true",help="Open original development tools and diagnostics")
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
        if args.advanced or args.core:
            from .ui import launch
            launch(root,core_only=args.core)
        else:
            from tools.research_workspace.ui import launch
            launch()
    except ImportError as exc:
        if exc.name in ("tkinter", "_tkinter"):
            parser.exit(1, "Tkinter is missing. See tools/brandbridge_console/README.md.\n")
        raise


if __name__ == "__main__":
    main()
