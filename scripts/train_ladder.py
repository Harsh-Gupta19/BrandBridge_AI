"""Train and evaluate the ranker ladder E1 to E6 on the work database (Part 10).

    python scripts/train_ladder.py                               # full feature set
    python scripts/train_ladder.py --feature-set rubric_blind    # without the rubric's features
    python scripts/train_ladder.py --no-register                 # evaluate only, save nothing

Needs WORK_DATABASE_URL (and DATABASE_URL pointing at the same work database, because the
discovery service that builds the candidate pairs reads it), scikit-learn and xgboost: run it
in the ML container, see scripts/run_experiment.py for the docker command. Writes
experiment_runs rows, docs/ml/report/ranker_runs.md and, unless --no-register, the best
artifact under backend/models/ranker/ with an inactive model_versions row.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: E402, F401
from app.modeldev.train_ladder import run  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--train-split", default="train")
    parser.add_argument("--eval-split", default="validation", choices=["validation", "test"])
    parser.add_argument("--feature-set", default="full", choices=["full", "rubric_blind"])
    parser.add_argument("--top-n", type=int, default=75)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--no-register", action="store_true")
    parser.add_argument("--allow-test", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    results = run(
        train_split=args.train_split,
        eval_split=args.eval_split,
        feature_set=args.feature_set,
        top_n=args.top_n,
        k=args.k,
        register=not args.no_register,
        allow_test=args.allow_test,
    )
    print(json.dumps({k: v for k, v in results.items() if k in {"pairs", "registered"}}, indent=2))
    print(f"| rung | P@{args.k} | NDCG@{args.k} | MAP@{args.top_n} | R@{args.top_n} | AUC |")
    print("|---|---:|---:|---:|---:|---:|")
    for variant, m in results.items():
        if variant in {"pairs", "registered"}:
            continue
        auc = m.get("auc")
        print(
            f"| {variant} | {m[f'p@{args.k}']:.3f} | {m[f'ndcg@{args.k}']:.3f} | "
            f"{m[f'map@{args.top_n}']:.3f} | {m[f'r@{args.top_n}']:.3f} | "
            f"{'' if auc is None else f'{auc:.3f}'} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
