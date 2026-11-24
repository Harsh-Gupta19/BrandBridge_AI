"""Evaluate RAG retrieval on the eval set from build_retrieval_eval (RAG F3).

    python -m scripts.eval_retrieval --db rag-work --split dev  --scope brand  [--mode hybrid]
    python -m scripts.eval_retrieval --db rag-work --split dev  --sweep          # dev only
    python -m scripts.eval_retrieval --db rag-work --split dev  --chunking       # dev only
    python -m scripts.eval_retrieval --db rag-work --split test --scope brand    # run once

Hit: a returned chunk (top 10) belongs to the gold document AND contains the normalised
evidence string. Reports recall@1/@5/@10 and MRR@10 overall, by kind and by language;
p50/p95 latency (warm encoder, first query excluded); and, for NOT_COVERED questions, the
top-1 vector and fused score distributions (p10/p50/p90) next to the answered ones.

Brand scope (the asking brand's documents) is the main metric; global scope (every READY
document) is the stress test.

--sweep and --chunking run on DEV only. The sweep embeds each question once, caches the top
50 vector and keyword candidates, and scores every setting from that cache (latency for the
sweep is the cached pass's). --chunking re-chunks + embeds the dev brands' sheets with
spec-only headings in memory (no DB writes) and compares with the stored sentence-case
chunks on the same questions. The test split is never used for tuning.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

import numpy as np

from scripts._db import DATABASES, use_database

K_EVAL = 10
N_MAX = 50


def normalise(text: str) -> str:
    return " ".join(text.replace("•", " ").replace(" ", " ").lower().split())


def pct(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    return float(np.percentile(np.array(values, dtype=float), q))


@dataclass
class Cached:
    row: dict
    qvec: np.ndarray | None
    vector: list[tuple[UUID, float]] = field(default_factory=list)  # (chunk, similarity)
    keyword: list[UUID] = field(default_factory=list)
    latency_ms: float = 0.0


@dataclass
class Metrics:
    n: int = 0
    hits: dict[int, int] = field(default_factory=lambda: {1: 0, 5: 0, 10: 0})
    rr: float = 0.0

    def add(self, rank: int | None) -> None:
        self.n += 1
        for cut in self.hits:
            if rank is not None and rank <= cut:
                self.hits[cut] += 1
        if rank is not None:
            self.rr += 1.0 / rank

    def row(self) -> dict[str, float]:
        n = max(self.n, 1)
        return {"n": self.n, "r@1": self.hits[1] / n, "r@5": self.hits[5] / n,
                "r@10": self.hits[10] / n, "mrr": self.rr / n}


def hit_rank(ranked: list[UUID], gold_doc: str, evidence: str,
             info: dict[UUID, tuple[str, str]]) -> int | None:
    needle = normalise(evidence)
    for rank, chunk_id in enumerate(ranked[:K_EVAL], start=1):
        document_id, chunk_text = info[chunk_id]
        if document_id == gold_doc and needle in chunk_text:
            return rank
    return None


def report(title: str, ranked_by_row: list[tuple[dict, list[UUID]]],
           info: dict[UUID, tuple[str, str]], latencies: list[float]) -> dict:
    overall, by_kind, by_lang = Metrics(), defaultdict(Metrics), defaultdict(Metrics)
    for row, ranked in ranked_by_row:
        if row["expected"] != "ANSWERED":
            continue
        rank = hit_rank(ranked, row["document_id"], row["evidence"], info)
        overall.add(rank)
        by_kind[row["kind"]].add(rank)
        by_lang[row["language"]].add(rank)
    result = {"overall": overall.row(),
              "by_kind": {k: m.row() for k, m in sorted(by_kind.items())},
              "by_language": {k: m.row() for k, m in sorted(by_lang.items())},
              "latency_ms": {"p50": pct(latencies, 50), "p95": pct(latencies, 95)}}
    print(f"\n== {title}")
    _print_table(result)
    return result


def _print_table(result: dict) -> None:
    def line(name: str, m: dict) -> str:
        return (f"  {name:<14} n={m['n']:<5} r@1={m['r@1']:.3f} r@5={m['r@5']:.3f} "
                f"r@10={m['r@10']:.3f} mrr={m['mrr']:.3f}")
    print(line("overall", result["overall"]))
    for name, m in result["by_kind"].items():
        print(line(f"kind {name}", m))
    for name, m in result["by_language"].items():
        print(line(f"lang {name}", m))
    lat = result["latency_ms"]
    print(f"  latency ms p50={lat['p50']:.1f} p95={lat['p95']:.1f}")


def score_report(cached_rows: list[tuple[dict, float | None, float | None]]) -> dict:
    """Top-1 vector similarity and fused score: NOT_COVERED vs answered."""
    out: dict[str, dict[str, dict[str, float]]] = {}
    for label, expected in (("not_covered", "NOT_COVERED"), ("answered", "ANSWERED")):
        vec = [v for r, v, _ in cached_rows if r["expected"] == expected and v is not None]
        fused = [f for r, _, f in cached_rows if r["expected"] == expected and f is not None]
        out[label] = {
            "top1_vector": {f"p{q}": round(pct(vec, q), 4) for q in (10, 50, 90)},
            "top1_fused": {f"p{q}": round(pct(fused, q), 5) for q in (10, 50, 90)},
            "n": len(vec),
        }
    print("\n== top-1 scores, NOT_COVERED vs answered")
    for label, d in out.items():
        print(f"  {label:<12} n={d['n']:<5} vector {d['top1_vector']}  fused {d['top1_fused']}")
    return out


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Evaluate RAG retrieval.")
    parser.add_argument("--db", required=True, choices=sorted(DATABASES))
    parser.add_argument("--split", required=True, choices=["dev", "test"])
    parser.add_argument("--scope", choices=["brand", "global"], default="brand")
    parser.add_argument("--mode", choices=["hybrid", "vector", "keyword"], default="hybrid")
    parser.add_argument("--candidates", type=int)
    parser.add_argument("--rrf-k", type=int)
    parser.add_argument("--neighbours", choices=["on", "off"])
    parser.add_argument("--sweep", action="store_true", help="settings grid (dev only)")
    parser.add_argument("--chunking", action="store_true",
                        help="sentence-case vs spec-heading chunking (dev only)")
    parser.add_argument("--limit", type=int, help="first N questions (smoke runs)")
    parser.add_argument("--out", type=Path, help="write the results JSON here")
    args = parser.parse_args()
    if (args.sweep or args.chunking) and args.split != "dev":
        parser.error("--sweep and --chunking run on the dev split only")
    target = use_database(args.db)

    from app.ai.rag.retrieve import keyword_query, rrf_fuse
    from app.ai.rag.scope import BrandScope, GlobalScope
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.repositories.chunk_search_repo import ChunkSearchRepository
    from app.services.knowledge import default_encoder
    from app.services.retrieval import Retriever

    path = Path(settings.bb_data) / "rag_eval" / f"retrieval_{args.split}.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    if args.limit:
        rows = rows[: args.limit]
    encoder = default_encoder()
    if encoder is None:
        print("The E5 encoder isn't available (SEARCH_MODEL_PATH).")
        return 2
    encoder.query("warm up")  # model load, excluded from latency
    db = SessionLocal()
    repo = ChunkSearchRepository(db)

    def scope_for(row: dict):
        return BrandScope(UUID(row["brand_profile_id"])) if args.scope == "brand" else GlobalScope()

    def chunk_info(ids: set[UUID]) -> dict[UUID, tuple[str, str]]:
        found = repo.chunks(list(ids))
        return {cid: (str(r.document_id), normalise(r.text)) for cid, r in found.items()}

    print(f"database={target} split={args.split} scope={args.scope} questions={len(rows)} "
          f"answered={sum(r['expected'] == 'ANSWERED' for r in rows)}")
    results: dict = {"split": args.split, "scope": args.scope}

    if not (args.sweep or args.chunking):
        retriever = Retriever(db, encoder, candidates=args.candidates, rrf_k=args.rrf_k,
                              neighbours=None if args.neighbours is None
                              else args.neighbours == "on")
        ranked_rows, latencies, scores = [], [], []
        for i, row in enumerate(rows):
            t = time.perf_counter()
            result = retriever.search(row["question"], scope_for(row), K_EVAL, args.mode)
            elapsed = (time.perf_counter() - t) * 1000
            db.rollback()
            if i:
                latencies.append(elapsed)
            ranked_rows.append((row, [c.chunk_id for c in result.chunks]))
            top_vec = result.vector_candidates[0].score if result.vector_candidates else None
            top_fused = result.chunks[0].fused_score if result.chunks else None
            scores.append((row, top_vec, top_fused))
        info = chunk_info({cid for _, ranked in ranked_rows for cid in ranked})
        settings_used = {"mode": args.mode, "candidates": retriever.candidates,
                         "rrf_k": retriever.rrf_k, "neighbours": retriever.neighbours}
        results["settings"] = settings_used
        results["metrics"] = report(f"{args.split} / {args.scope} / {settings_used}",
                                    ranked_rows, info, latencies)
        results["scores"] = score_report(scores)
        _write(args.out, results)
        db.close()
        return 0

    # ---- cached pass (sweep / chunking): one embedding and top-50 lists per question ----
    cached: list[Cached] = []
    started = time.perf_counter()
    for i, row in enumerate(rows):
        t = time.perf_counter()
        qvec = encoder.query(row["question"])
        vector = repo.vector_candidates(qvec, scope_for(row), N_MAX)
        keyword = repo.keyword_candidates(keyword_query(row["question"]), scope_for(row), N_MAX)
        db.rollback()
        cached.append(Cached(row, qvec, [(c.chunk_id, c.score) for c in vector],
                             [c.chunk_id for c in keyword], (time.perf_counter() - t) * 1000))
        if (i + 1) % 1000 == 0:
            print(f"  cached {i + 1}/{len(rows)} ({time.perf_counter() - started:.0f}s)",
                  flush=True)
    latencies = [c.latency_ms for c in cached[1:]]

    if args.sweep:
        ids = {cid for c in cached for cid, _ in c.vector} | {cid for c in cached for cid in c.keyword}
        info = chunk_info(ids)
        rows_by_id = repo.chunks(list(ids))
        neighbour_map = {cid: [n.chunk_id for n in found]
                         for cid, found in repo.neighbours(list(rows_by_id.values())).items()}
        db.rollback()

        def ranked(c: Cached, mode: str, n: int, k: int, neighbours: bool) -> list[UUID]:
            vec = [cid for cid, _ in c.vector[:n]]
            kw = c.keyword[:n]
            lists = {"vector": [vec], "keyword": [kw], "hybrid": [vec, kw]}[mode]
            out = [cid for cid, _ in rrf_fuse([lst for lst in lists if lst], k=k)][:K_EVAL]
            if neighbours:
                expanded: list[UUID] = []
                for cid in out:
                    for x in [cid, *neighbour_map.get(cid, [])]:
                        if x not in expanded:
                            expanded.append(x)
                out = expanded[:K_EVAL]
                for x in out:
                    if x not in info:
                        info.update(chunk_info({x}))
            return out

        grid = [("vector", 30, 60, False), ("keyword", 30, 60, False)]
        grid += [("hybrid", n, k, False) for n in (20, 30, 50) for k in (30, 60)]
        table = []
        for mode, n, k, nb in grid:
            res = report(f"{mode} candidates={n} rrf_k={k} neighbours={nb}",
                         [(c.row, ranked(c, mode, n, k, nb)) for c in cached], info, latencies)
            table.append({"mode": mode, "candidates": n, "rrf_k": k, "neighbours": nb,
                          **res["overall"], "by_language": res["by_language"],
                          "by_kind": res["by_kind"]})
        best = max((t for t in table if t["mode"] == "hybrid"),
                   key=lambda t: (round(t["r@5"], 3), -t["candidates"]))
        for nb in (True,):
            res = report(f"hybrid candidates={best['candidates']} rrf_k={best['rrf_k']} "
                         f"neighbours={nb}",
                         [(c.row, ranked(c, "hybrid", best["candidates"], best["rrf_k"], nb))
                          for c in cached], info, latencies)
            table.append({"mode": "hybrid", "candidates": best["candidates"],
                          "rrf_k": best["rrf_k"], "neighbours": nb, **res["overall"],
                          "by_language": res["by_language"], "by_kind": res["by_kind"]})
        print("\n== sweep (dev, " + args.scope + " scope); latency of the cached pass "
              f"p50={pct(latencies, 50):.1f} ms p95={pct(latencies, 95):.1f} ms")
        print(f"  {'mode':<8} {'cand':>4} {'rrf':>4} {'nbr':>4}  r@1    r@5    r@10   mrr")
        for t in table:
            print(f"  {t['mode']:<8} {t['candidates']:>4} {t['rrf_k']:>4} "
                  f"{'on' if t['neighbours'] else 'off':>4}  {t['r@1']:.3f}  {t['r@5']:.3f}  "
                  f"{t['r@10']:.3f}  {t['mrr']:.3f}")
        results["sweep"] = table
        results["scores"] = score_report(
            [(c.row, c.vector[0][1] if c.vector else None,
              rrf_fuse([[x for x, _ in c.vector[:30]], c.keyword[:30]], k=60)[0][1]
              if (c.vector or c.keyword) else None) for c in cached])

    if args.chunking:
        results["chunking"] = chunking_experiment(db, encoder, cached, args.scope)
    _write(args.out, results)
    db.close()
    return 0


def chunking_experiment(db, encoder, cached: list[Cached], scope_name: str) -> dict:
    """Spec-only headings vs sentence-case (stored) chunks, dev brands, in memory only."""
    from sqlalchemy import text

    from app.ai.rag.chunk import chunk
    from app.ai.rag.extract import extract_pdf
    from app.ai.rag.retrieve import keyword_query, rrf_fuse
    from app.services.knowledge import file_path

    if scope_name != "brand":
        print("--chunking compares brand-scope retrieval; use --scope brand")
    doc_ids = sorted({c.row["document_id"] for c in cached})
    docs = db.execute(text(
        "SELECT id::text, brand_profile_id::text, title, storage_uri FROM documents "
        "WHERE id::text = ANY(:ids)"), {"ids": doc_ids}).all()
    stored = db.execute(text(
        "SELECT c.document_id::text, c.chunk_text, c.embedding::text FROM document_chunks c "
        "WHERE c.document_id::text = ANY(:ids) ORDER BY c.document_id, c.chunk_index"),
        {"ids": doc_ids}).all()
    db.rollback()

    variants: dict[str, dict[str, list[tuple[str, str, np.ndarray]]]] = {
        "sentence_case (stored)": defaultdict(list), "spec_headings": defaultdict(list)}
    brand_of = {d.id: d.brand_profile_id for d in docs}
    for document_id, chunk_text, vec in stored:
        variants["sentence_case (stored)"][brand_of[document_id]].append(
            (document_id, chunk_text, np.array(json.loads(vec), dtype=np.float32)))
    started = time.perf_counter()
    texts: list[tuple[str, str, str]] = []
    for d in docs:
        extracted = extract_pdf(file_path(d.storage_uri), d.title, sentence_case_headings=False)
        texts += [(d.brand_profile_id, d.id, c.text) for c in chunk(extracted, encoder.count_tokens)]
    vectors = encoder.passages([t for _, _, t in texts])
    for (brand, document_id, chunk_text), vec in zip(texts, vectors, strict=True):
        variants["spec_headings"][brand].append((document_id, chunk_text, vec))
    print(f"\n  spec-heading chunks: {len(texts)} (embedded in memory in "
          f"{time.perf_counter() - started:.0f}s); sentence-case stored: {len(stored)}")

    out = {}
    for name, by_brand in variants.items():
        per_mode = {m: Metrics() for m in ("vector", "keyword", "hybrid")}
        for c in cached:
            row = c.row
            if row["expected"] != "ANSWERED":
                continue
            pool = by_brand.get(row["brand_profile_id"], [])
            if not pool:
                for m in per_mode.values():
                    m.add(None)
                continue
            matrix = np.stack([v for _, _, v in pool])
            order = np.argsort(-(matrix @ c.qvec))[:30].tolist()
            query = keyword_query(row["question"])
            kw = []
            if query:
                kw = [int(i) - 1 for (i,) in db.execute(text(
                    "SELECT x.i FROM unnest(CAST(:texts AS text[])) WITH ORDINALITY AS x(t, i), "
                    "websearch_to_tsquery('simple', :q) q "
                    "WHERE to_tsvector('simple', x.t) @@ q "
                    "ORDER BY ts_rank_cd(to_tsvector('simple', x.t), q) DESC, x.i LIMIT 30"),
                    {"texts": [t for _, t, _ in pool], "q": query}).all()]
            needle = normalise(row["evidence"])
            for mode, lists in (("vector", [order]), ("keyword", [kw]),
                                ("hybrid", [order, kw])):
                fused = [i for i, _ in rrf_fuse([lst for lst in lists if lst], k=60)][:K_EVAL]
                rank = next((r for r, i in enumerate(fused, start=1)
                             if pool[i][0] == row["document_id"]
                             and needle in normalise(pool[i][1])), None)
                per_mode[mode].add(rank)
        db.rollback()
        out[name] = {m: metrics.row() for m, metrics in per_mode.items()}
    print("\n== chunking experiment (dev, brand scope, candidates 30, rrf_k 60)")
    for name, modes in out.items():
        print(f"  {name:<24} " + "  ".join(f"{m}: r@5={v['r@5']:.3f} r@1={v['r@1']:.3f}"
                                           for m, v in modes.items()))
    return out


def _write(path: Path | None, results: dict) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str),
                    encoding="utf-8")
    print(f"\nresults written to {path}")


if __name__ == "__main__":
    sys.exit(main())
