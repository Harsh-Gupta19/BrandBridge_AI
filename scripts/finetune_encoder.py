"""Fine-tune multilingual-e5-small on the train split and score it on validation (step 9).

    python scripts/finetune_encoder.py --epochs 1 --batch-size 16

Needs WORK_DATABASE_URL, sentence-transformers and torch: run it in the ML container (see
scripts/run_experiment.py for the docker command). Writes two experiment_runs rows (the base
model and the fine-tuned one, both scored in memory on validation), appends to
docs/ml/report/retrieval_runs.md and saves the weights under backend/models/encoder/<name>.
The API keeps using the base model until the report's decision says otherwise.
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
from app.modeldev.finetune_encoder import run, table  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--name", default="e5-small-ft-v1")
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--min-grade", type=int, default=2)
    parser.add_argument("--max-per-campaign", type=int, default=8)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--top-n", type=int, default=75)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    results = run(
        name=args.name,
        epochs=args.epochs,
        batch_size=args.batch_size,
        min_grade=args.min_grade,
        max_per_campaign=args.max_per_campaign,
        k=args.k,
        top_n=args.top_n,
    )
    print(
        json.dumps({k: v for k, v in results.items() if k not in ("base", "fine-tuned")}, indent=2)
    )
    print(table(results, args.k, args.top_n))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
