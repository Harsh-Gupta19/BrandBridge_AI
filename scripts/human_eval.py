"""The one-time evaluation against the human pair labels (freeze v2 test campaigns, Part 10).

    python scripts/human_eval.py --labels /data/eval/pair_labels_v2.json

Needs WORK_DATABASE_URL (and DATABASE_URL on the same work database), numpy, scikit-learn and
xgboost: run it in the ML container with the v2 data folder mounted, for example

    docker run --rm --network brandbridge-work_default -v "${PWD}:/work" \
      -v "$HOME/brandbridge_data_v2:/data" -e PYTHONPATH=/work/backend \
      -e DATABASE_URL=... -e WORK_DATABASE_URL=... -w /work brandbridge_ai-ml:latest \
      python scripts/human_eval.py --labels /data/eval/pair_labels_v2.json

Writes experiment_runs rows (run_name human-test) and docs/ml/report/human_eval.md. Run it
once, at the end: these labels never train or tune anything.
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
from app.modeldev.human_eval import run  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--labels", required=True, type=Path, help="eval/pair_labels_v2.json")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--top-n", type=int, default=75)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    summary = run(args.labels, k=args.k, top_n=args.top_n)
    print(json.dumps(summary["labels"], indent=2))
    for group, results in summary["groups"].items():
        print(f"\n=== {group}: {results['pairs']} pairs, {results['diagnostics']}")
        print(f"| scorer | P@{args.k} | NDCG@{args.k} | hit@{args.k} | MAP | AUC |")
        print("|---|---:|---:|---:|---:|---:|")
        for variant, m in results.items():
            if variant in {"diagnostics", "pairs"}:
                continue
            auc = m.get("auc")
            print(
                f"| {variant} | {m[f'p@{args.k}']:.3f} | {m[f'ndcg@{args.k}']:.3f} | "
                f"{m[f'hit@{args.k}']:.3f} | {m[f'map@{args.top_n}']:.3f} | "
                f"{'' if auc is None else f'{auc:.3f}'} |"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
