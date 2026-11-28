"""Run 3 deadline step (README §17 "Run 3", step 2): outcomes at 2.8 s and 5 s from one run.

    python -m scripts.rag_deadline_sim --db rag-work --results f6_dev_full_run3_deadline8.jsonl

Reads a dev run made with a generous single deadline (8 s) and, per item and deadline D:
the model's answer when it succeeded and retrieval + model time + 0.1 s (the reserve) fits
D; otherwise the item's run 3 fallback, recomputed here exactly as the service builds it
(same retrieval, ``extractive(..., weighted=True)``, the brands' names excluded). A model
request that failed (503, error) is a fallback at both deadlines. Latency at D is the real
time when the answer fits, else D. Model-free; dev only.

Writes <results stem>_at<D>.jsonl (same fields as eval_guidelines, so scripts.rag_judge can
grade it) and prints status accuracy, NOT_COVERED precision, fallbacks and p50 / p95.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scripts._db import DATABASES, use_database

RESERVE_MS = 100


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--db", required=True, choices=sorted(DATABASES))
    p.add_argument("--results", required=True)
    p.add_argument("--deadlines", type=float, nargs="+", default=[2.8, 5.0])
    args = p.parse_args()
    use_database(args.db)

    from uuid import UUID

    from app.ai.rag.extractive import extract
    from app.ai.rag.scope import BrandScope
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.repositories.chunk_search_repo import ChunkSearchRepository
    from app.services.knowledge import default_encoder
    from app.services.knowledge_answer import FALLBACK_NOT_FOUND_TEXT, _citation
    from app.services.retrieval import Retriever
    from scripts.eval_guidelines import pct

    base = Path(settings.bb_data) / "rag_eval" / "results"
    src = base / args.results
    rows = [json.loads(x) for x in src.read_text(encoding="utf-8").splitlines() if x.strip()]
    if any(r.get("split") != "dev" for r in rows):
        print("dev results only. Stopping.")
        return 1
    db = SessionLocal()
    retriever = Retriever(db, default_encoder())
    fallbacks = {}
    for r in rows:
        found = retriever.search(r["question"], BrandScope(UUID(r["brand_profile_id"])))
        chunks = found.chunks
        brands = ChunkSearchRepository(db).brand_names([c.document_id for c in chunks])
        quote = extract(r["question"], [(f"c{i}", c.text) for i, c in enumerate(chunks, 1)],
                        titles=[c.title for c in chunks], exclude=brands, weighted=True)
        by_cid = {f"c{i}": c for i, c in enumerate(chunks, 1)}
        fallbacks[r["id"]] = (
            {"status": "ANSWERED", "answer": quote.answer,
             "citations": [_citation(by_cid[c]) for c in quote.citations]}
            if quote else {"status": "NOT_COVERED", "answer": FALLBACK_NOT_FOUND_TEXT,
                           "citations": []})
    db.close()

    for deadline in args.deadlines:
        out, lat_all, lat_model = [], [], []
        for r in rows:
            lat = r["latency_ms"]
            spent = lat.get("retrieve", 0) + lat.get("llm", 0)
            model_ok = r["fallback"] == "none" and r["llm_calls"] > 0
            fits = model_ok and spent + RESERVE_MS <= deadline * 1000
            if fits or r["llm_calls"] == 0:  # model answer in time (or no model needed)
                row = dict(r)
                ms = spent
            else:
                fb = fallbacks[r["id"]]
                row = {**r, **fb, "fallback": "extractive",
                       "error_category": "timeout" if model_ok else r.get("error_category")}
                row["status_ok"] = row["status"] == r["kind"]
                ms = min(spent, deadline * 1000) if not model_ok else deadline * 1000
            row["simulated_deadline_s"] = deadline
            row["simulated_ms"] = round(ms, 1)
            out.append(row)
            lat_all.append(ms)
            if row["fallback"] == "none" and r["llm_calls"] > 0:
                lat_model.append(ms)
        path = src.with_name(f"{src.stem}_at{deadline:g}.jsonl")
        path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out),
                        encoding="utf-8")
        predicted_nc = [x for x in out if x["status"] == "NOT_COVERED"]
        print(f"deadline {deadline:g} s: status {sum(x['status_ok'] for x in out)}/{len(out)}  "
              f"NC precision {sum(x['kind'] == 'NOT_COVERED' for x in predicted_nc)}/"
              f"{len(predicted_nc)}  fallbacks {sum(x['fallback'] != 'none' for x in out)}  "
              f"p50/p95 all {pct(lat_all, 50)}/{pct(lat_all, 95)} ms  model-answered "
              f"{len(lat_model)} p50/p95 {pct(lat_model, 50)}/{pct(lat_model, 95)} ms  "
              f"→ {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
