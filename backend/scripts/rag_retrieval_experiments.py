"""Run 3 retrieval experiments, DEV only, model-free, no database writes (README §17).

    python -m scripts.rag_retrieval_experiments --db rag-work --per-kind 120 \
        --reranker <path to cross-encoder snapshot>

On a stratified sample of dev ANSWERED retrieval questions (``--per-kind`` per question type,
fixed seed), brand scope, scored like scripts/eval_retrieval (hit = a top-10 chunk of the gold
document containing the evidence string):

1. ``baseline``: the app's retrieval as configured (Retriever.search, k=10).
2. ``rerank``: the same top 10 re-ordered by a local CPU cross-encoder on (question, chunk
   text); reports the added latency per question.
3. ``prefix``: chunks of the sampled brands re-embedded in memory with their inline
   subheadings named in the prefix ("<title> — <section> (How to use, FAQ): …", chunks not
   split), against an in-memory control on the stored text and vectors; vector + keyword
   (Postgres full text on the in-memory texts) fused by RRF with the app's settings.

The test split is refused. Prints r@1 / r@5 / MRR overall and for how_to_use and faq.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from uuid import UUID

import numpy as np

from scripts._db import DATABASES, use_database
from scripts.eval_retrieval import K_EVAL, Metrics, normalise, pct

SUBHEADING = re.compile(r"^[A-Z][A-Za-z'’ /&-]{2,38}$")


def subheadings(text: str) -> list[str]:
    """Short title-like lines followed by more text: the sheet's inline subsections."""
    body = text.split(": ", 1)[1] if ": " in text.split("\n", 1)[0] else text
    lines = [ln.strip() for ln in body.split("\n")]
    out = []
    for i, line in enumerate(lines[:-1]):
        if SUBHEADING.match(line) and len(line.split()) <= 6 and lines[i + 1]:
            out.append(line)
    return out[:4]


def with_prefix(text: str) -> str:
    head, sep, rest = text.partition(": ")
    labels = subheadings(text)
    if not sep or not labels or "\n" in head:
        return text
    return f"{head} ({', '.join(labels)}): {rest}"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--db", required=True, choices=sorted(DATABASES))
    p.add_argument("--per-kind", type=int, default=120)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--reranker", type=Path, help="cross-encoder snapshot folder (skip if none)")
    p.add_argument("--skip-prefix", action="store_true")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    use_database(args.db)

    from sqlalchemy import text

    from app.ai.rag.retrieve import keyword_query, rrf_fuse
    from app.ai.rag.scope import BrandScope
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.services.knowledge import default_encoder
    from app.services.retrieval import Retriever

    rows = [json.loads(x) for x in (Path(settings.bb_data) / "rag_eval" / "retrieval_dev.jsonl")
            .read_text(encoding="utf-8").splitlines() if x.strip()]
    rows = [r for r in rows if r["split"] == "dev" and r["expected"] == "ANSWERED"]
    by_kind = defaultdict(list)
    for r in rows:
        by_kind[r["kind"]].append(r)
    rng = random.Random(args.seed)
    sample = [r for k in sorted(by_kind) for r in rng.sample(by_kind[k],
                                                            min(args.per_kind, len(by_kind[k])))]
    encoder = default_encoder()
    encoder.query("warm up")
    db = SessionLocal()
    retriever = Retriever(db, encoder)
    results: dict[str, dict] = {}

    def summarise(name: str, ranks: list[tuple[dict, int | None]], extra: dict | None = None):
        overall, kinds = Metrics(), defaultdict(Metrics)
        for row, rank in ranks:
            overall.add(rank)
            kinds[row["kind"]].add(rank)
        results[name] = {"overall": overall.row(), **{k: kinds[k].row() for k in
                                                       ("how_to_use", "faq")}, **(extra or {})}
        o = results[name]
        print(f"  {name:<18} r@1 {o['overall']['r@1']:.3f}  r@5 {o['overall']['r@5']:.3f}  "
              f"MRR {o['overall']['mrr']:.3f} | how_to_use r@1 {o['how_to_use']['r@1']:.3f} "
              f"| faq r@1 {o['faq']['r@1']:.3f}" + (f" | {extra}" if extra else ""))

    def rank_of(row, ranked: list[tuple[str, str]]) -> int | None:
        needle = normalise(row["evidence"])
        return next((i for i, (doc, body) in enumerate(ranked[:K_EVAL], start=1)
                     if doc == row["document_id"] and needle in normalise(body)), None)

    print(f"dev sample: {len(sample)} ANSWERED questions ({args.per_kind} per kind, seed "
          f"{args.seed}); brand scope; hit = gold document + evidence in the top {K_EVAL}")
    retrieved = []
    lat = []
    for row in sample:
        t = time.perf_counter()
        found = retriever.search(row["question"], BrandScope(UUID(row["brand_profile_id"])),
                                 k=K_EVAL)
        lat.append((time.perf_counter() - t) * 1000)
        retrieved.append((row, [(str(c.document_id), c.text) for c in found.chunks]))
    db.rollback()
    base_ranks = [(r, rank_of(r, ch)) for r, ch in retrieved]
    summarise("baseline", base_ranks,
              {"p50_ms": round(pct(lat, 50)), "p95_ms": round(pct(lat, 95))})
    # FIX 3 prompt trim: recall when only the top k excerpts reach the model.
    recall_at = {f"r@{k}": round(sum(rk is not None and rk <= k for _, rk in base_ranks)
                                 / len(base_ranks), 4) for k in range(1, 6)}
    results["recall_at_k"] = recall_at
    print(f"  recall@k (prompt top-k): {recall_at}")

    if args.reranker:
        from sentence_transformers import CrossEncoder

        model = CrossEncoder(str(args.reranker), max_length=512, device="cpu")
        model.predict([("warm up", "warm up")])
        extra, ranks = [], []
        for row, chunks in retrieved:
            t = time.perf_counter()
            scores = model.predict([(row["question"], body) for _, body in chunks]) \
                if chunks else []
            order = [chunks[i] for i in np.argsort(-np.asarray(scores))] if chunks else []
            extra.append((time.perf_counter() - t) * 1000)
            ranks.append((row, rank_of(row, order)))
        summarise("rerank_top10", ranks, {"added_p50_ms": round(pct(extra, 50)),
                                          "added_p95_ms": round(pct(extra, 95))})

    if not args.skip_prefix:
        brands = sorted({r["brand_profile_id"] for r in sample})
        stored = db.execute(text(
            "SELECT d.brand_profile_id::text, c.document_id::text, c.chunk_text, "
            "c.embedding::text FROM document_chunks c JOIN documents d ON d.id = c.document_id "
            "WHERE d.brand_profile_id::text = ANY(:b) AND d.ingest_status = 'READY' "
            "ORDER BY c.document_id, c.chunk_index"), {"b": brands}).all()
        db.rollback()
        control = defaultdict(list)
        changed_texts = []
        for brand, doc, body, vec in stored:
            control[brand].append((doc, body, np.array(json.loads(vec), dtype=np.float32)))
            changed_texts.append((brand, doc, with_prefix(body)))
        t = time.perf_counter()
        vecs = encoder.passages([b for _, _, b in changed_texts])
        prefixed = defaultdict(list)
        for (brand, doc, body), v in zip(changed_texts, vecs, strict=True):
            prefixed[brand].append((doc, body, np.asarray(v, dtype=np.float32)))
        n_changed = sum(a[2] != with_prefix(a[2]) for a in stored)
        print(f"  prefix: {len(stored)} chunks of {len(brands)} brands re-embedded in "
              f"{time.perf_counter() - t:.0f}s; {n_changed} got subheadings in the prefix")
        qvecs = {r["id"]: np.asarray(encoder.query(r["question"]), dtype=np.float32)
                 for r in sample}
        for name, pools in (("memory_control", control), ("memory_prefix", prefixed)):
            ranks = []
            for row in sample:
                pool = pools.get(row["brand_profile_id"], [])
                if not pool:
                    ranks.append((row, None))
                    continue
                matrix = np.stack([v for _, _, v in pool])
                vec_order = np.argsort(-(matrix @ qvecs[row["id"]]))[:settings.rag_candidates]
                query = keyword_query(row["question"])
                kw = []
                if query:
                    kw = [int(i) - 1 for (i,) in db.execute(text(
                        "SELECT x.i FROM unnest(CAST(:t AS text[])) WITH ORDINALITY AS x(t, i), "
                        "websearch_to_tsquery('simple', :q) q "
                        "WHERE to_tsvector('simple', x.t) @@ q "
                        "ORDER BY ts_rank_cd(to_tsvector('simple', x.t), q) DESC, x.i LIMIT :n"),
                        {"t": [b for _, b, _ in pool], "q": query,
                         "n": settings.rag_candidates}).all()]
                fused = [i for i, _ in rrf_fuse([lst for lst in (vec_order.tolist(), kw) if lst],
                                                k=settings.rag_rrf_k)][:K_EVAL]
                ranks.append((row, rank_of(row, [(pool[i][0], pool[i][1]) for i in fused])))
            db.rollback()
            summarise(name, ranks)
    db.close()
    if args.out:
        args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
