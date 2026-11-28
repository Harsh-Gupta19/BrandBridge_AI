"""Model-free replay of the extractive fallback on the dev split (run 3, FIX 4; README §17).

    python -m scripts.rag_fallback_replay --db rag-work
    python -m scripts.rag_fallback_replay --db rag-work --weights 0.8 1.0 1.2 1.5

For every dev ANSWERED / NOT_COVERED item: retrieve in the item's brand scope exactly as the
answer service does, then run the fallback as if the model had timed out, once with run 2's
rule ("f61": at least 2 shared content words) and once per ``--weights`` value with run 3's
weighted rule. No model call, no write. The test split is refused.

Per variant: status accuracy (a quote = ANSWERED, no quote = NOT_COVERED), NOT_COVERED
precision / recall, and for ANSWERED items a content proxy: the share of the expected
answer's content words found in the quote ("hit" when at least ``--hit`` of them are).
The proxy only ranks variants; the graded number stays the team's correctness grading.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scripts._db import DATABASES, use_database


def content_recall(expected: str, quote: str) -> float:
    from app.ai.rag.extractive import _match, _words
    from app.ai.rag.retrieve import keyword_query

    query = keyword_query(expected)
    terms = {t for t in (query.split(" or ") if query else []) if len(t) > 2}
    if not terms:
        return 0.0
    words = _words(quote)
    return sum(any(_match(w, t) for w in words) for t in terms) / len(terms)


def score(rows: list[dict], hit: float) -> dict:
    answered = [r for r in rows if r["kind"] == "ANSWERED"]
    nc = [r for r in rows if r["kind"] == "NOT_COVERED"]
    predicted_nc = [r for r in rows if r["status"] == "NOT_COVERED"]
    return {
        "status_ok": sum(r["status"] == r["kind"] for r in rows), "n": len(rows),
        "answered_quoted": sum(r["status"] == "ANSWERED" for r in answered),
        "answered_hits": sum(r["recall"] >= hit for r in answered), "answered_n": len(answered),
        "nc_ok": sum(r["status"] == "NOT_COVERED" for r in nc), "nc_n": len(nc),
        "nc_precision": round(sum(r["kind"] == "NOT_COVERED" for r in predicted_nc)
                              / len(predicted_nc), 3) if predicted_nc else None,
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--db", required=True, choices=sorted(DATABASES))
    p.add_argument("--split", default="dev", choices=("dev",))
    p.add_argument("--weights", type=float, nargs="+", default=[0.8, 1.0, 1.2, 1.5, 1.8])
    p.add_argument("--hit", type=float, default=0.4)
    p.add_argument("--out", type=Path, help="per-item results (JSONL); default none")
    args = p.parse_args()
    use_database(args.db)

    from uuid import UUID

    from app.ai.rag.extractive import extract
    from app.ai.rag.scope import BrandScope
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.repositories.chunk_search_repo import ChunkSearchRepository
    from app.services.knowledge import default_encoder
    from app.services.retrieval import Retriever

    base = Path(settings.bb_data) / "rag_eval"
    items = [json.loads(x) for x in (base / "guideline_eval.jsonl").read_text(
        encoding="utf-8").splitlines() if x.strip()]
    items = [i for i in items if i["split"] == "dev" and i["kind"] != "OUT_OF_SCOPE"]
    encoder = default_encoder()
    db = SessionLocal()
    retriever = Retriever(db, encoder)
    variants = {"f61": {}} | {f"run3@{w}": {"weighted": True, "min_weight": w}
                              for w in args.weights}
    results: dict[str, list[dict]] = {v: [] for v in variants}
    per_item = []
    try:
        for item in items:
            found = retriever.search(item["question"], BrandScope(UUID(item["brand_profile_id"])))
            chunks = [(f"c{i}", c.text) for i, c in enumerate(found.chunks, start=1)]
            titles = [c.title for c in found.chunks]
            brands = ChunkSearchRepository(db).brand_names([c.document_id for c in found.chunks])
            row = {"id": item["id"], "kind": item["kind"]}
            for name, kw in variants.items():
                quote = extract(item["question"], chunks, titles=titles, exclude=brands, **kw)
                status = "ANSWERED" if quote else "NOT_COVERED"
                recall = content_recall(item.get("expected_answer") or "", quote.answer) \
                    if quote and item["kind"] == "ANSWERED" else 0.0
                results[name].append({"kind": item["kind"], "status": status, "recall": recall})
                row[name] = {"status": status, "recall": round(recall, 2)}
            per_item.append(row)
    finally:
        db.close()
    print(f"dev items: {len(items)} (ANSWERED + NOT_COVERED); hit = content recall >= {args.hit}")
    print(f"{'variant':<12} {'status':>8} {'ans quoted':>11} {'ans hits':>9} {'NC ok':>7} "
          f"{'NC prec':>8}")
    summary = {}
    for name, rows in results.items():
        s = summary[name] = score(rows, args.hit)
        print(f"{name:<12} {s['status_ok']:>4}/{s['n']:<3} {s['answered_quoted']:>6}/"
              f"{s['answered_n']:<4} {s['answered_hits']:>4}/{s['answered_n']:<4} "
              f"{s['nc_ok']:>3}/{s['nc_n']:<3} {s['nc_precision']!s:>8}")
    if args.out:
        args.out.write_text("".join(json.dumps(r) + "\n" for r in per_item), encoding="utf-8")
        args.out.with_name(args.out.stem + "_summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
