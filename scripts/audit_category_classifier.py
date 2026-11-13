"""Run Step 1 only: local saved-evidence audit and explicitly configured taxonomy rescore."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.ml.evaluation.category_audit import run_audit  # noqa: E402
from app.ml.training.category_classification.config import REPO, local_path  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(
            "experiments/category_classification/configs/step01_saved_evidence_audit.yaml"
        ),
    )
    args = parser.parse_args()
    values = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    required = {
        "dataset_dir",
        "baseline_run",
        "tuned_run",
        "mapping_file",
        "output_root",
        "prior_review",
        "seed",
    }
    if set(values) != required:
        parser.error("Audit config must contain exactly the documented artifact paths and seed")
    paths = {key: local_path(value) for key, value in values.items() if key != "seed"}
    output = paths["output_root"]
    allowed = REPO / "experiments/category_classification/outputs"
    if output.is_relative_to(REPO) and not output.is_relative_to(allowed):
        parser.error("Caption-bearing analysis outputs must be outside Git or in ignored outputs/")
    destination = run_audit(**paths, seed=values["seed"])
    print(
        f"Step 1 only; no training or database access. Audit: {destination / 'supplementary_audit.md'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
