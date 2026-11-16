"""Compare sentence encoders on the same retrieval task, in memory (Part 10, encoder ladder).

    python scripts/compare_encoders.py --split validation \
        --model intfloat/multilingual-e5-small --model intfloat/multilingual-e5-base --model BAAI/bge-m3

For every model: encode the pool creators' stored source texts exactly as the creator
representation does (profile passage + caption chunks as passages, combined 50/50 and
normalised), encode each campaign's stored camp-r1 text as a query, rank by cosine, and score
with the harness (weak-v1 labels). Nothing is written to the vector tables: models with other
dimensions (e5-base 768, bge-m3 1024) cannot share them, and this is a comparison, not a
rollout. Results go to experiment_runs (variant ``semantic/<model>``) and the report table.

Runs for hours on CPU for the larger models; start it in a detached container:

    docker run -d --name bb-encoders --network brandbridge-work_default -v "${PWD}:/work" \
      -v brandbridge_ai_hf_cache:/hf-cache -e HF_HOME=/hf-cache -e PYTHONPATH=/work/backend \
      -e WORK_DATABASE_URL=... -w /work brandbridge_ai-ml:latest python scripts/compare_encoders.py
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: E402, F401
from app.database.work_session import WorkSessionLocal  # noqa: E402
from app.ml.evaluation.harness import Evaluation, evaluate_rankings  # noqa: E402
from app.modeldev.encoder_eval import encode_campaigns, encode_creators  # noqa: E402
from app.modeldev.harness import RunResult, load_dataset, rank_by_cosine, record  # noqa: E402

logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--model", action="append", default=[], help="HF model name (repeatable)")
    parser.add_argument("--split", default="validation", choices=["train", "validation", "test"])
    parser.add_argument("--allow-test", action="store_true")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--top-n", type=int, default=75)
    parser.add_argument("--batch-size", type=int, default=32)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    models = args.model or [
        "intfloat/multilingual-e5-small",
        "intfloat/multilingual-e5-base",
        "BAAI/bge-m3",
    ]

    from sentence_transformers import SentenceTransformer

    with WorkSessionLocal() as db:
        data = load_dataset(db, args.split, allow_test=args.allow_test)
        grades = data.grades
        ids = [c.facts.creator_id for c in data.creators]
        print(Evaluation.table_header(args.k, args.top_n))
        for name in models:
            started = time.perf_counter()
            model = SentenceTransformer(name, device="cpu")
            matrix = encode_creators(model, name, data, args.batch_size)
            queries = encode_campaigns(model, name, data, args.batch_size)
            encode_seconds = time.perf_counter() - started
            rankings = {
                cid: rank_by_cosine(q, matrix, ids, args.top_n) for cid, q in queries.items()
            }
            evaluation = evaluate_rankings(rankings, grades, k=args.k, top_n=args.top_n)
            result = RunResult(
                variant=f"semantic/{name.rsplit('/', 1)[-1]}"[:48],
                split=data.split,
                evaluation=evaluation,
                notes=f"in-memory encoder comparison; dims={matrix.shape[1]}; encode_seconds={encode_seconds:.0f}",
            )
            record(db, result, model_version=f"{name.rsplit('/', 1)[-1]}/cmp"[:32])
            print(
                result.evaluation.table_row(f"{data.split}/{result.variant}")
                + f"  ({encode_seconds:.0f}s)"
            )
            del model
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
