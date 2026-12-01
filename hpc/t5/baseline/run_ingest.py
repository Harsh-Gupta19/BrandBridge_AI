"""Baseline B0: product-sheet PDFs through scripts/load_product_docs.py on a clone (worker env).

    cd backend
    DATABASE_URL=<bb_t5_base_* clone> C:/bb_t5_runtimes/worker_py312/Scripts/python \
        ../hpc/t5/baseline/run_ingest.py --label g_ingest --limit 200

The PDFs are read from the local data folder (settings.bb_data/product_docs; nothing is copied or
downloaded). The template already holds every manifest entry as READY, so on the clone only, the
first N manifest entries' PRODUCT_SHEET documents are deleted first (chunks cascade); the loader
then creates and ingests them from scratch: extract, chunk, embed (E5 fd1525a9), write. The
loader's --db rag-work would read .env.rag-work: the harness replaces that lookup so the clone's
DATABASE_URL is used and no env file is read. Spans: ingest.document / extract / chunk / embed /
write under baseline.ingest_b0. Writes hpc/t5/reports/data/<label>.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

T5 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(T5 / "flows"))
import harness as H  # noqa: E402
from run_search import peak_rss_mb  # noqa: E402

DATA = T5 / "reports" / "data"
FLAGS = ("T5_INGEST_LINEAR_CHUNK", "T5_INGEST_BATCH", "T5_INGEST_BATCH_SIZE", "T5_INGEST_GROUP",
         "T5_INGEST_BULKWRITE", "T5_INGEST_WRITE_MODE", "EMBED_THREADS")
STAGES = ("ingest.extract", "ingest.chunk", "ingest.embed", "ingest.write")


def stage_split(path: Path) -> dict:
    """Seconds per ingest stage from the run's span file, the rest of ingest.document as
    "other" (status updates, commits), and the encoder counters."""
    tot = {k: 0.0 for k in ("document", *STAGES)}
    enc_n = enc_texts = docs = 0
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            d = json.loads(line)
            if d.get("type") != "span":
                continue
            name = d["span"]
            if name in ("ingest.document", "ingest.group"):
                tot["document"] += d["wall_s"]
                docs += 1 if name == "ingest.document" else 0
                enc_n += d.get("enc_n", 0)
                enc_texts += d.get("enc_texts", 0)
            elif name in STAGES:
                tot[name] += d["wall_s"]
    out = {k.removeprefix("ingest."): round(v, 3) for k, v in tot.items()}
    out["other"] = round(tot["document"] - sum(tot[k] for k in STAGES), 3)
    out.update(encode_calls=enc_n, encode_texts=enc_texts,
               texts_per_call=round(enc_texts / enc_n, 3) if enc_n else None)
    return out


def batching(st: dict) -> dict | None:
    if not st.get("batches"):
        return None
    return {**st, "batch_fill_pct": round(100 * st["pieces"] / st["slots"], 2),
            "padding_waste_pct": round(100 * (1 - st["real_tokens"] / st["padded_tokens"]), 2)}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True)
    p.add_argument("--limit", type=int, default=200)
    a = p.parse_args()
    url = os.environ.get("DATABASE_URL", "")
    H.check_clone(url)
    db_name = urlsplit(url).path.lstrip("/")
    run_dir = H.REPO / "profiles" / "flows" / db_name
    run_dir.mkdir(parents=True, exist_ok=True)
    env = H.prepare_env(url, run_dir, "http://127.0.0.1:9")
    H.import_app(env)
    import sentence_transformers  # noqa: F401  (before the frozen clock: see ml_step.py)
    import torch  # noqa: F401

    from hpc.profiling import spans
    from hpc.t5 import instrument
    from hpc.t5.checks.common import frozen_date
    from hpc.t5.flows import win_compat

    instrument.apply(force=True)
    win_compat.apply()
    rid = spans.new_run_id(a.label.replace("_", "-"))
    spans.configure(enabled=True, run_id=rid)

    from app.core.config import settings
    from app.database.session import SessionLocal
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from scripts import _db
    from scripts import load_product_docs as loader

    root = Path(settings.bb_data)
    entries = json.loads((root / "product_docs" / "manifest.json").read_text(encoding="utf-8"))
    entries = sorted(entries["files"], key=lambda e: e["pdf_path"])[: a.limit]
    checksums = [hashlib.sha256((root / e["pdf_path"]).read_bytes()).hexdigest()
                 for e in entries if (root / e["pdf_path"]).is_file()]
    pdf_bytes = sum((root / e["pdf_path"]).stat().st_size for e in entries
                    if (root / e["pdf_path"]).is_file())
    with SessionLocal() as db:  # clone only (check_clone above)
        deleted = db.execute(text(
            "DELETE FROM documents WHERE document_type = 'PRODUCT_SHEET' "
            "AND checksum = ANY(:c)"), {"c": checksums}).rowcount
        db.commit()

    def use_clone(name: str) -> str:  # replaces the .env.rag-work lookup
        return f"clone {db_name}"

    _db.use_database = loader.use_database = use_clone
    commits = {"n": 0}
    real_commit = Session.commit

    def counted_commit(self):  # commits during the load (the loader's own session)
        commits["n"] += 1
        return real_commit(self)

    Session.commit = counted_commit
    sys.argv = ["load_product_docs", "--db", "rag-work", "--limit", str(a.limit)]
    pin = json.loads((T5 / "flows" / "workload_pin.json").read_text(encoding="utf-8"))
    cpu0 = time.process_time()
    t0 = time.perf_counter()
    with frozen_date(date.fromisoformat(pin["as_of_date"])), \
            spans.span("baseline.ingest_b0", label=a.label, limit=a.limit):
        status = loader.main()
    wall = time.perf_counter() - t0
    cpu_s = time.process_time() - cpu0
    Session.commit = real_commit
    spans.flush()
    stages = stage_split(H.REPO / "profiles" / "spans" / f"{rid}.jsonl")
    with SessionLocal() as db:
        counts = dict(db.execute(text(
            "SELECT d.ingest_status, count(*) FROM documents d WHERE d.document_type = "
            "'PRODUCT_SHEET' AND d.checksum = ANY(:c) GROUP BY 1"), {"c": checksums}).all())
        chunks, embedded = db.execute(text(
            "SELECT count(*), count(c.embedding) FROM document_chunks c JOIN documents d ON "
            "d.id = c.document_id WHERE d.document_type = 'PRODUCT_SHEET' AND d.checksum = "
            "ANY(:c)"), {"c": checksums}).one()
    out = {"label": a.label, "run_id": rid, "database": db_name, "exit": status,
           "manifest_entries": len(entries), "pdfs_found": len(checksums),
           "pdf_mb": round(pdf_bytes / 2**20, 2), "deleted_first": deleted,
           "wall_s": round(wall, 3), "status_counts": counts, "chunks": chunks,
           "chunks_embedded": embedded,
           "docs_per_s": round(len(checksums) / wall, 3) if wall else None,
           "chunks_per_s": round(chunks / wall, 3) if wall else None,
           "stages": stages, "process_cpu_s": round(cpu_s, 3), "peak_rss_mb": peak_rss_mb(),
           "batching": batching(getattr(loader, "BATCH_STATS", None) or {}),
           "commits": commits["n"], "flags": {k: os.environ.get(k) for k in FLAGS}}
    (DATA / f"{a.label}.json").write_text(json.dumps(out, indent=1, default=str) + "\n",
                                                   encoding="utf-8")
    print(json.dumps(out, default=str))
    return 0 if status == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
