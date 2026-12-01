"""Correctness gate for E1 (corpus cache) and E2 (shared encoder + query LRU), on the local
snapshot only (never Supabase): every fixture query, both audiences (brand view, creator view),
both MATCHING_V2 modes, with the optimisation off and on, must give the same top-10 (same ids in
the same order, same scores). Also times the corpus read and a warm search.

    cd backend && DATABASE_URL=postgresql+psycopg:///bb_t8?host=/tmp \
        .venv/bin/python ../hpc/t8/scripts/gate_e1e2.py --out ../hpc/t8/reports/E1E2/gate.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

if "supabase" in os.environ.get("DATABASE_URL", "") or not os.environ.get("DATABASE_URL"):
    sys.exit("Set DATABASE_URL to the local snapshot (postgresql+psycopg:///bb_t8?host=/tmp).")

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.ai.embeddings.search_encoder import E5SearchEncoder, shared_encoder  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.schemas.search import SearchKind, SearchRequest  # noqa: E402
from app.services.search import SearchService  # noqa: E402
from app.services.search_cache import SearchCorpusCache  # noqa: E402


def top10(response) -> list[tuple]:
    return [(h.kind.value, str(h.id), h.rank_score, h.semantic_similarity, h.lexical_score)
            for h in response.items]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--queries", type=int, default=200)
    args = parser.parse_args()
    queries = json.loads((ROOT / "hpc/t8/fixtures.json").read_text())["searches"][: args.queries]

    engine = create_engine(os.environ["DATABASE_URL"])

    @event.listens_for(engine, "connect")
    def read_only(dbapi, _record):  # noqa: ANN001
        with dbapi.cursor() as cur:
            cur.execute("SET default_transaction_read_only = on")
        dbapi.commit()

    model = Path(settings.search_model_path)
    if not model.is_absolute():
        model = ROOT / model
    plain_encoder = E5SearchEncoder(model)
    shared = shared_encoder(model, query_cache_size=512)
    result = {"queries": len(queries), "cases": [], "mismatches": 0, "compared": 0}
    with Session(engine) as db:
        for fallback in (False, True):
            for actor, kind in ((None, SearchKind.CREATOR), (SearchKind.CREATOR, SearchKind.CAMPAIGN)):
                plain = SearchService(db, plain_encoder, keyword_fallback=fallback)
                cache = SearchCorpusCache(ttl_s=3600)
                fast = SearchService(db, shared, keyword_fallback=fallback, corpus_cache=cache)
                case = {"matching_v2": fallback, "audience": "creator" if actor else "brand",
                        "kind": kind.value, "mismatches": [], "plain_ms": [], "fast_ms": []}
                for q in queries:
                    request = SearchRequest(q=q, kind=kind, limit=10)
                    t = time.perf_counter()
                    a = plain.search(request, actor_kind=actor)
                    case["plain_ms"].append((time.perf_counter() - t) * 1000)
                    t = time.perf_counter()
                    b = fast.search(request, actor_kind=actor)
                    case["fast_ms"].append((time.perf_counter() - t) * 1000)
                    result["compared"] += 1
                    if top10(a) != top10(b) or a.total != b.total or a.counts != b.counts:
                        case["mismatches"].append(q)
                for key in ("plain_ms", "fast_ms"):
                    values = case.pop(key)
                    case[key.replace("_ms", "")] = {
                        "median_ms": round(statistics.median(values), 2),
                        "p95_ms": round(sorted(values)[int(0.95 * len(values)) - 1], 2),
                        "first_ms": round(values[0], 2)}
                case["cache_hits"], case["cache_misses"] = cache.hits, cache.misses
                result["mismatches"] += len(case["mismatches"])
                result["cases"].append(case)
                print(json.dumps(case))
    result["query_lru"] = {"hits": shared.query_hits, "misses": shared.query_misses}
    # E2's vector check: the LRU returns exactly what a fresh encode gives.
    probe = queries[:20]
    result["lru_vectors_identical"] = all(
        (shared.query(q) == plain_encoder.query(q)).all() for q in probe)
    result["passed"] = result["mismatches"] == 0 and result["lru_vectors_identical"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2))
    print("GATE", "PASSED" if result["passed"] else "FAILED", f"{result['compared']} searches,",
          result["mismatches"], "mismatches")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
