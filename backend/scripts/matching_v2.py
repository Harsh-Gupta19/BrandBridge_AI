"""Matching v2 CLI (thin; the logic is in app.ml.training.matching_v2).

    cd backend
    python -m scripts.matching_v2 post-dates                   (read-only, local DB: post id -> published_at)
    python -m scripts.matching_v2 p2 --dates-run <post_dates run folder>

`post-dates` reads only `creator_content_items.id, published_at` from the local database (refused otherwise) in a
READ ONLY transaction and writes them to a private run folder. `p2` reads files only. Outputs go to private run
folders under .local/evidence/matching_v2/runs; nothing is written to the database.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def post_dates(args) -> dict:
    import pyarrow as pa
    import pyarrow.parquet as pq
    from sqlalchemy import text

    import app.models  # noqa: F401  (registers every mapper)
    from app.ml.training.matching_experiment.db_guard import require_local_settings
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v2.config import P2Config
    from scripts.content_intelligence import connection_session

    config = P2Config()
    require_local_settings()
    with connection_session() as db:
        db.execute(text("set transaction read only"))
        if db.execute(text("show transaction_read_only")).scalar() != "on":
            raise SystemExit("could not open a read-only transaction")
        rows = [{"post_id": str(r[0]), "published_at": r[1]}
                for r in db.execute(text("SELECT id, published_at FROM creator_content_items ORDER BY id"))]
        db.rollback()
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "post_dates", config) as run:
        path = run.folder / "post_dates.parquet"
        pq.write_table(pa.Table.from_pylist(rows, schema=pa.schema(
            [("post_id", pa.string()), ("published_at", pa.timestamp("us", tz="UTC"))])), path)
        (run.folder / "SHA256SUMS").write_text(f"{sha256_file(path)}  {path.name}\n")
        run.metrics = {"posts": len(rows), "without_date": sum(r["published_at"] is None for r in rows)}
        run.outputs = [path]
    return {"run": run.folder.name, **run.metrics}


def p2(args) -> dict:
    from app.ml.training.matching_v2 import p2 as runner
    from app.ml.training.matching_v2.config import P2Config

    config = P2Config()
    dates = Path(args.dates_run) / "post_dates.parquet"
    runner.verify(dates)

    def encoder():
        from app.ml.inference.content_encoder import PinnedContentEncoder

        return PinnedContentEncoder(REPO_ROOT / config.encoder_dir)

    folder = runner.run(REPO_ROOT, dates, encoder, config)
    return {"run": folder.name, "timings": json.loads((folder / "timings.json").read_text())}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("post-dates")
    q = sub.add_parser("p2")
    q.add_argument("--dates-run", type=Path, required=True)
    a = p.parse_args(argv)
    print(json.dumps({"post-dates": post_dates, "p2": p2}[a.command](a), indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
