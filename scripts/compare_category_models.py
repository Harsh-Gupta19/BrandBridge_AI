"""Compare category classifiers for the probe on the work database (Part 10, step 8).

    python scripts/compare_category_models.py [--k 15] [--top 3]

Needs WORK_DATABASE_URL, numpy and scikit-learn: run it in the ML container (see
scripts/run_experiment.py for the docker command). Appends docs/ml/report/category_runs.md and
experiment_runs rows (run_name category-classifiers).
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

import app.models  # noqa: E402, F401
from app.modeldev.compare_categories import run  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--k", type=int, default=15)
    parser.add_argument("--top", type=int, default=3)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    results = run(k=args.k, top=args.top)
    print(f"| method | creators | P@1 | Recall@{args.top} |")
    print("|---|---:|---:|---:|")
    for method, m in results.items():
        r = m.get(f"recall_at_{args.top}")
        print(
            f"| {method} | {int(m['creators'])} | {m['p_at_1']:.3f} | {'' if r is None or r != r else f'{r:.3f}'} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
