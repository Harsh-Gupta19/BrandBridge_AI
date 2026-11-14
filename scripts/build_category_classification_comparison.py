"""Validate/build offline frozen candidate comparisons; never load a model."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ml.evaluation.category_frozen_comparison import (
    REGISTRY,
    build,
    checked_candidate,
    scenario_ids,
    validate_register,
)
from app.ml.training.category_classification.config import REPO, local_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["validate", "build"])
    parser.add_argument("--register", default=REGISTRY)
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=scenario_ids(active_only=True),
        choices=scenario_ids(),
    )
    parser.add_argument(
        "--output", default="experiments/category_classification/outputs/comparisons"
    )
    args = parser.parse_args()
    registry = local_path(args.register)
    if args.action == "validate":
        register, development, context = validate_register(registry)
        result = []
        for candidate in register["candidates"]:
            _, status = checked_candidate(candidate, context, development)
            result.append(
                {
                    "candidate": candidate["candidate_id"],
                    "verification": status["verification"],
                    "gaps": status["missing"],
                }
            )
        print(
            json.dumps(
                {"development_posts": len(development), "candidates": result}, indent=2
            )
        )
    else:
        output = local_path(args.output)
        if output.is_relative_to(REPO) and not output.is_relative_to(
            REPO / "experiments/category_classification/outputs"
        ):
            raise ValueError(
                "Reports with private captions must be under ignored outputs/ or outside the repository"
            )
        directory = build(registry, args.scenarios, output)
        print("Report:", directory / "report.html")
        print("Validation:", directory / "validation_summary.json")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, FileNotFoundError) as error:
        print(f"Frozen comparison: {error}", file=sys.stderr)
        raise SystemExit(1) from error
