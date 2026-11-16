"""Build content clusters and topics for creators (step 17), optionally evaluate them.

    python scripts/build_clusters.py                       # every discoverable creator
    python scripts/build_clusters.py --limit 50            # the first 50
    python scripts/build_clusters.py --creator <uuid>      # one creator
    python scripts/build_clusters.py --evaluate            # score labels against the v2 caption categories

Uses DATABASE_URL (the local copy, or the work database for the research data). Needs the
encoder and scikit-learn: run it in the ML container (see scripts/run_experiment.py).
--evaluate writes an experiment_runs row on the same database and appends to
docs/ml/report/cluster_runs.md.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text  # noqa: E402

import app.models  # noqa: E402, F401
from app.database.session import SessionLocal  # noqa: E402
from app.models.experiment_run import ExperimentRun  # noqa: E402
from app.services.content_clusters import (  # noqa: E402
    CLUSTER_VERSION,
    ClusterBuilder,
    score_sets,
    truth_from_captions,
)

REPORT = ROOT_DIR / "docs" / "ml" / "report" / "cluster_runs.md"


def evaluate(db, limit: int | None) -> dict:
    """Per creator with clusters and labelled captions: cluster category labels vs the
    categories covering >= 10 % of the labelled captions."""
    rows = db.execute(
        text(
            """
            SELECT r.creator_id, r.topic_metadata->'clusters' AS clusters
            FROM creator_representations r
            WHERE r.is_current AND r.topic_metadata ? 'clusters'
            ORDER BY r.creator_id
            """
        )
    ).all()
    if limit:
        rows = rows[:limit]
    scores = []
    for creator_id, clusters in rows:
        captions = db.execute(
            text(
                "SELECT metrics_json FROM creator_content_items "
                "WHERE creator_id = :cid AND metrics_json ? 'content_categories'"
            ),
            {"cid": creator_id},
        ).all()
        truth = truth_from_captions([m for (m,) in captions])
        if not truth:
            continue
        predicted = {c["label"] for c in (clusters or {}).get("labels", []) if c.get("kind") == "category"}  # fmt: skip
        scores.append(score_sets(predicted, truth))
    n = len(scores)
    summary = {
        "creators": n,
        "precision": round(sum(s["precision"] for s in scores) / n, 4) if n else None,
        "recall": round(sum(s["recall"] for s in scores) / n, 4) if n else None,
        "f1": round(sum(s["f1"] for s in scores) / n, 4) if n else None,
        "truth": "metrics_json.content_categories, share >= 0.1 (freeze v2, content-cat-v2-strong)",
    }
    db.add(
        ExperimentRun(
            run_name="content-clusters",
            variant=CLUSTER_VERSION,
            dataset_version="freeze-v2",
            feature_version=None,
            model_version=CLUSTER_VERSION,
            split_strategy=None,
            metrics=summary,
            notes="cluster category labels vs the team's caption categories",
        )
    )
    db.commit()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    if not REPORT.exists():
        REPORT.write_text(
            "# Content cluster runs\n\nAppended by `scripts/build_clusters.py --evaluate`. For each "
            "creator with clusters and team-labelled captions, the cluster labels that are taxonomy "
            "categories are compared with the categories covering at least a tenth of the labelled "
            "captions.\n\n| when (UTC) | version | creators | precision | recall | F1 |\n"
            "|---|---|---:|---:|---:|---:|\n",
            encoding="utf-8",
        )
    with REPORT.open("a", encoding="utf-8") as f:
        f.write(
            f"| {datetime.now(UTC):%Y-%m-%d %H:%M} | {CLUSTER_VERSION} | {n} | "
            f"{summary['precision'] or 0:.3f} | {summary['recall'] or 0:.3f} | {summary['f1'] or 0:.3f} |\n"
        )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--creator", action="append", type=UUID, default=[])
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--evaluate", action="store_true")
    parser.add_argument("--no-build", action="store_true", help="evaluate only")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    with SessionLocal() as db:
        if not args.no_build:
            summary = ClusterBuilder(db).rebuild(args.creator or None, limit=args.limit)
            print(json.dumps(summary, indent=2))
        if args.evaluate:
            print(json.dumps(evaluate(db, args.limit), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
