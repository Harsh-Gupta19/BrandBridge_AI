"""Export Output02/03 raw payload JSON to Parquet before the storage squash drops it.

Read-only against the explicit local dev database (OUTPUT01_DEV_DATABASE_URL, guarded); writes
Parquet files plus a SHA-256 manifest under .local/storage_squash/payloads/. Each row keeps the
prediction id, post id, model version text, input hash and the payload exactly as stored.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

TABLES = {
    "output02_commercial": "content_item_commercial_intent_predictions",
    "output03_language": "content_item_language_predictions",
}


def main() -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq
    import sqlalchemy as sa
    from app.core.output01_shadow_config import dev_url

    out = ROOT / ".local/storage_squash/payloads" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True, exist_ok=False)
    engine = sa.create_engine(dev_url(), hide_parameters=True)
    manifest = {"source": "bb_output01_phase3_dev", "files": {}}
    with engine.connect() as c:
        c.execute(sa.text("SET TRANSACTION READ ONLY"))
        manifest["alembic_head"] = c.scalar(sa.text("SELECT version_num FROM alembic_version"))
        for name, table in TABLES.items():
            rows = c.execute(sa.text(
                f"SELECT id::text, content_item_id::text, model_version, input_hash, payload::text "
                f"FROM {table} ORDER BY id"
            )).all()
            db_count = c.scalar(sa.text(f"SELECT count(*) FROM {table}"))
            payload_bytes = c.scalar(sa.text(f"SELECT sum(pg_column_size(payload)) FROM {table}"))
            arrow = pa.table({
                "id": [r[0] for r in rows], "content_item_id": [r[1] for r in rows],
                "model_version": [r[2] for r in rows], "input_hash": [r[3] for r in rows],
                "payload_json": [r[4] for r in rows],
            })
            path = out / f"{name}.parquet"
            pq.write_table(arrow, path, compression="zstd")
            back = pq.read_table(path)
            assert back.num_rows == db_count == len(rows), (name, back.num_rows, db_count)
            # Round-trip: every payload parses and equals the stored JSON.
            stored = {r[0]: json.loads(r[4]) for r in rows}
            for pid, text in zip(back.column("id").to_pylist(), back.column("payload_json").to_pylist(), strict=True):
                assert json.loads(text) == stored[pid]
            manifest["files"][path.name] = {
                "table": table, "rows": back.num_rows, "db_rows": db_count,
                "bytes": path.stat().st_size, "db_payload_bytes": int(payload_bytes or 0),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        c.rollback()
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"folder": str(out.relative_to(ROOT)), **manifest}, indent=2))


if __name__ == "__main__":
    main()
