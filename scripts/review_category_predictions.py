"""Prepare, validate or report exploratory human reviews; CPU, saved predictions only."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.ml.inference.category_review.core import generate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "validate", "report"])
    parser.add_argument(
        "--config", type=Path, required=True, help="JSON paths/settings, no credentials"
    )
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text())
        print(json.dumps(generate(config, args.action), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, OSError) as error:
        print("Human review: " + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
