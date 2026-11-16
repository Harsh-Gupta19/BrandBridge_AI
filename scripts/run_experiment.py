"""Run a retrieval experiment on the work database and record it (Build Manual Part 10).

    python scripts/run_experiment.py --variant semantic --split train
    python scripts/run_experiment.py --variant all --split validation
    python scripts/run_experiment.py --variant semantic --split test --allow-test   # once, at the end

Variants: semantic (the stored camp-r1 vector against the creator vectors), category (the
structured baseline: category overlap, platform, language, followers), random.
Needs WORK_DATABASE_URL in the root .env and numpy, so run it in the ML container:

    docker run --rm --network brandbridge-work_default -v "${PWD}:/work" -e PYTHONPATH=/work/backend \
      -e WORK_DATABASE_URL=postgresql+psycopg://postgres:<pw>@brandbridge-work:5432/brandbridge \
      -w /work brandbridge_ai-ml:latest python scripts/run_experiment.py --variant all --split train

Each run writes one experiment_runs row (on the work database) and one line in
docs/ml/report/retrieval_runs.md.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: E402, F401  (registers every mapper)
from app.ml.evaluation.harness import Evaluation  # noqa: E402
from app.modeldev.harness import RETRIEVERS, run  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--variant", default="all", choices=[*RETRIEVERS, "all"])
    parser.add_argument("--split", default="train", choices=["train", "validation", "test"])
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--top-n", type=int, default=75)
    parser.add_argument("--allow-test", action="store_true")
    parser.add_argument("--notes", default="")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    variants = list(RETRIEVERS) if args.variant == "all" else [args.variant]
    results = run(
        variants,
        args.split,
        k=args.k,
        top_n=args.top_n,
        allow_test=args.allow_test,
        notes=args.notes,
    )
    print(Evaluation.table_header(args.k, args.top_n))
    for result in results:
        print(result.evaluation.table_row(f"{result.split}/{result.variant}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
