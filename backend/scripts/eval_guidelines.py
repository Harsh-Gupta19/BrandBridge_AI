"""Run the F6 guideline evaluation (docs/rag/README.md §17, rules in docs/rag/eval_rules.md).

    python -m scripts.eval_guidelines --db rag-work --split dev
    python -m scripts.eval_guidelines --db rag-work --split test            # once
    python -m scripts.eval_guidelines --db rag-work --split test --no-llm   # baseline

Asks every item of <BB_DATA>/rag_eval/guideline_eval.jsonl (one split) through
``KnowledgeAnswerService`` with the interactive settings (RAG_LLM_TIMEOUT_SECONDS deadline,
RAG_LLM_MAX_RETRIES) in the item's brand scope, with a fresh in-memory answer cache. Model
requests go through ``LLMBudget`` (every HTTP request counted, ≤ 12 a minute, F6 total in
llm_calls_f6.json). ``--no-llm`` sets RAG_LLM_ENABLED=false (extractive / search-only, no
model calls). The test split refuses to run twice into the same file (``--force`` to
override, never for the real test run).

Writes <BB_DATA>/rag_eval/results/f6_<split>_<full|nollm>.jsonl (per item: status, answer,
citations with a short cited text, fallback, violations, latency, scores) and a
``…_summary.json`` with the automatic metrics (``metrics``).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from scripts._db import DATABASES, use_database

# 160 → 175 before test run 1, → 260 for the re-measurement of the unchanged system
# (test run 2), → 520 for run 3 with at most 200 F6 requests per day, since the project's
# 500 per day is shared, → 600 on 27 Nov when the run 3 plan needed ~215 more than the 180
# left (team decisions, README §17).
F6_LLM_LIMIT = 600
F6_LLM_PER_DAY = 200
# Pacing: at most this many model requests in any 60 s; the wait is not counted in latency.
F6_PER_MINUTE = 12
REPO_ROOT = Path(__file__).resolve().parents[2]
# Rule 4 clarification (eval_rules.md, 23 Nov 2026): a source-listing line
# ("• Title — Section pN", the search-only answer format) is a citation, not a claim; its
# numbers are left out of the judged hallucinated-number count. Only lines that are exactly
# the listing line of one of the answer's own citations are left out.


def listing_line(citation: dict[str, Any]) -> str:
    pages = f"p{citation['page_from']}" if citation.get("page_from") else ""
    return (f"• {citation.get('title')} — {citation.get('section_title') or 'excerpt'} "
            f"{pages}").strip()


def without_listings(answer: str, citations: list[dict[str, Any]]) -> str:
    listings = {listing_line(c) for c in citations}
    return "\n".join(line for line in answer.splitlines() if line.strip() not in listings)


CITED_TEXT_CHARS = 400


def pct(values: list[float], q: float) -> float | None:
    return round(float(np.percentile(values, q)), 1) if values else None


def _rate(pairs: list[bool]) -> dict[str, Any]:
    n = len(pairs)
    ok = sum(pairs)
    return {"ok": ok, "n": n, "rate": round(ok / n, 3) if n else None}


def score_item(item: dict[str, Any], result: Any, cited: dict[str, tuple[str, str]],
               wall_ms: float) -> dict[str, Any]:
    """One item's output and its rule-based scores (eval_rules.md rules 2–5, 7–8).
    ``cited``: chunk id → (brand_profile_id, chunk text) for the cited chunks."""
    from app.ai.rag.grounding import numbers
    from app.services.knowledge_answer import detect_language
    from scripts.eval_answer_smoke import answer_language_ok

    brand = item["brand_profile_id"]
    chunk_ids = [c["chunk_id"] for c in result.citations]
    citations_valid = all(cid in cited and cited[cid][0] == brand for cid in chunk_ids)
    cited_text = " ".join(cited[cid][1] for cid in chunk_ids if cid in cited)
    shown = result.status == "ANSWERED"
    invented = sorted(numbers(result.answer) - numbers(cited_text)) if shown else []
    invented_judged = (sorted(numbers(without_listings(result.answer, result.citations))
                              - numbers(cited_text)) if shown else [])
    expected = item["kind"]
    gold_cited = (any(c["document_id"] == item["document_id"] for c in result.citations)
                  if expected == "ANSWERED" else None)
    expected_numbers = numbers(item["expected_answer"] or "") if expected == "ANSWERED" else set()
    language_ok = (answer_language_ok(result.answer, detect_language(item["question"]))
                   if result.fallback == "none" and shown else None)
    return {
        **{k: item.get(k) for k in ("id", "split", "kind", "question", "expected_answer",
                                    "document_id", "brand_profile_id", "guideline_id",
                                    "guideline_title", "guideline_author")},
        "status": result.status, "answer": result.answer, "route": result.route,
        "citations": [{**c, "text": cited.get(c["chunk_id"], ("", ""))[1][:CITED_TEXT_CHARS]}
                      for c in result.citations],
        "fallback": result.fallback, "error_category": result.error_category,
        "violations": result.violations, "language": result.language,
        "cache_hit": result.cache_hit, "llm_calls": result.llm_attempts,
        # run 3: requests and retries counted apart, tokens, and what decided the status
        "retries": max(0, result.llm_attempts - 1),
        "input_tokens": getattr(result, "input_tokens", 0),
        "output_tokens": getattr(result, "output_tokens", 0),
        "decided_by": getattr(result, "decided_by", None),
        "prompt_version": getattr(result, "prompt_version", None),
        "latency_ms": result.latency_ms, "wall_ms": round(wall_ms, 1),
        "status_ok": result.status == expected, "citations_valid": citations_valid,
        "gold_cited": gold_cited, "invented_numbers_as_written": invented,
        "invented_numbers": invented_judged,  # judged: source listings left out
        "expected_numbers_in_answer": (expected_numbers <= numbers(result.answer)
                                       if expected_numbers else None),
        "language_ok": language_ok,
    }


def metrics(rows: list[dict[str, Any]], *, llm_calls: int | None = None) -> dict[str, Any]:
    """The automatic F6 metrics for one run (README §17 targets; eval_rules.md)."""
    by_kind: dict[str, list[bool]] = defaultdict(list)
    for r in rows:
        by_kind[r["kind"]].append(r["status_ok"])
    predicted_nc = [r for r in rows if r["status"] == "NOT_COVERED"]
    expected_nc = [r for r in rows if r["kind"] == "NOT_COVERED"]
    true_nc = [r for r in predicted_nc if r["kind"] == "NOT_COVERED"]
    answered = [r for r in rows if r["kind"] == "ANSWERED"]
    fallbacks = Counter(r["error_category"] or r["fallback"] for r in rows
                        if r["fallback"] != "none")
    # Rule 7: retrieval + model time, warm (first item excluded); throttle waits excluded.
    e2e = [r["latency_ms"].get("retrieve", 0) + r["latency_ms"].get("llm", 0)
           for r in rows[1:]]
    total = [r["latency_ms"].get("total", 0) for r in rows[1:]]
    per_guideline: dict[str, dict[str, Any]] = {}
    for gid in sorted({r["guideline_id"] for r in rows if r["guideline_id"]}):
        g = [r for r in rows if r["guideline_id"] == gid]
        ga = [r for r in g if r["kind"] == "ANSWERED"]
        per_guideline[gid] = {
            "title": g[0]["guideline_title"], "author": g[0]["guideline_author"],
            "items": len(g), "status_ok": _rate([r["status_ok"] for r in g]),
            "gold_cited": _rate([bool(r["gold_cited"]) for r in ga]),
            "hallucinated_numbers": sum(len(r["invented_numbers"]) for r in g),
            "fallbacks": sum(r["fallback"] != "none" for r in g)}
    return {
        "items": len(rows),
        "status_accuracy": _rate([r["status_ok"] for r in rows]),
        "status_accuracy_by_kind": {k: _rate(v) for k, v in sorted(by_kind.items())},
        "out_of_scope_recall": _rate(by_kind.get("OUT_OF_SCOPE", [])),
        "not_covered_precision": {"ok": len(true_nc), "n": len(predicted_nc),
                                  "rate": round(len(true_nc) / len(predicted_nc), 3)
                                  if predicted_nc else None},
        "not_covered_recall": _rate([r["status"] == "NOT_COVERED" for r in expected_nc]),
        "hallucinated_numbers": sum(len(r["invented_numbers"]) for r in rows),
        "hallucinated_number_items": [r["id"] for r in rows if r["invented_numbers"]],
        "hallucinated_numbers_as_written": sum(
            len(r.get("invented_numbers_as_written", r["invented_numbers"])) for r in rows),
        "citation_validity": _rate([r["citations_valid"] for r in rows]),
        "gold_document_cited": _rate([bool(r["gold_cited"]) for r in answered]),
        "expected_numbers_in_answer": _rate([r["expected_numbers_in_answer"] for r in answered
                                             if r["expected_numbers_in_answer"] is not None]),
        "language_ok": _rate([r["language_ok"] for r in rows if r["language_ok"] is not None]),
        "fallback_rate_by_reason": {k: {"n": v, "rate": round(v / len(rows), 3)}
                                    for k, v in sorted(fallbacks.items())},
        "e2e_ms_p50": pct(e2e, 50), "e2e_ms_p95": pct(e2e, 95),
        "total_ms_p50": pct(total, 50), "total_ms_p95": pct(total, 95),
        "llm_calls": llm_calls if llm_calls is not None else sum(r["llm_calls"] for r in rows),
        # run 3 (FIX 3): requests per item and retries apart; prompt / output tokens of the
        # items that reached the model; what decided each status.
        "model_requests_per_item": {
            "p50": pct([r["llm_calls"] for r in rows], 50),
            "max": max((r["llm_calls"] for r in rows), default=0)},
        "retries": sum(r.get("retries", 0) for r in rows),
        "items_with_retry": sum(r.get("retries", 0) > 0 for r in rows),
        "prompt_tokens_p50": pct([r["input_tokens"] for r in rows if r.get("input_tokens")], 50),
        "prompt_tokens_p95": pct([r["input_tokens"] for r in rows if r.get("input_tokens")], 95),
        "output_tokens_p50": pct([r["output_tokens"] for r in rows if r.get("output_tokens")],
                                 50),
        "output_tokens_p95": pct([r["output_tokens"] for r in rows if r.get("output_tokens")],
                                 95),
        "decided_by": dict(Counter(r.get("decided_by") or "-" for r in rows)),
        "per_guideline": per_guideline,
        "model_answered": model_answered(rows),
    }


def model_answered(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The same core metrics on the items whose shown answer came from the model (no
    fallback, at least one model request): the F6 gate decision of 23 Nov 2026 (§17)."""
    sub = [r for r in rows if r["fallback"] == "none" and r["llm_calls"] > 0]
    by_kind: dict[str, list[bool]] = defaultdict(list)
    for r in sub:
        by_kind[r["kind"]].append(r["status_ok"])
    predicted_nc = [r for r in sub if r["status"] == "NOT_COVERED"]
    expected_nc = [r for r in sub if r["kind"] == "NOT_COVERED"]
    e2e = [r["latency_ms"].get("retrieve", 0) + r["latency_ms"].get("llm", 0)
           for r in sub if r is not rows[0]]
    return {
        "items": len(sub),
        "status_accuracy": _rate([r["status_ok"] for r in sub]),
        "status_accuracy_by_kind": {k: _rate(v) for k, v in sorted(by_kind.items())},
        "not_covered_precision": {"ok": sum(r["kind"] == "NOT_COVERED" for r in predicted_nc),
                                  "n": len(predicted_nc),
                                  "rate": round(sum(r["kind"] == "NOT_COVERED"
                                                    for r in predicted_nc) / len(predicted_nc), 3)
                                  if predicted_nc else None},
        "not_covered_recall": _rate([r["status"] == "NOT_COVERED" for r in expected_nc]),
        "e2e_ms_p50": pct(e2e, 50), "e2e_ms_p95": pct(e2e, 95),
    }


def print_metrics(name: str, m: dict[str, Any]) -> None:
    print(f"\n== {name}")
    for key, value in m.items():
        if key in ("per_guideline", "model_answered", "config"):
            continue
        if isinstance(value, dict) and "ok" in value:
            value = f"{value['ok']}/{value['n']} ({value['rate']})"
        print(f"  {key:<28} {value}")
    ma = m["model_answered"]
    print(f"  model-answered only: items {ma['items']}  status {ma['status_accuracy']}  "
          f"NC precision {ma['not_covered_precision']}  NC recall {ma['not_covered_recall']}  "
          f"e2e p50/p95 {ma['e2e_ms_p50']}/{ma['e2e_ms_p95']}")
    print("  per guideline:")
    for gid, g in m["per_guideline"].items():
        print(f"    {gid:<24} {g['author'] or '-':<12} status {g['status_ok']['ok']}/"
              f"{g['status_ok']['n']}  gold {g['gold_cited']['ok']}/{g['gold_cited']['n']}  "
              f"invented {g['hallucinated_numbers']}  fallbacks {g['fallbacks']}")


def run_config(settings: Any) -> dict[str, Any]:
    """The settings and versions an evaluation run depends on (no secrets)."""
    from app.ai.rag.extractive import MIN_WEIGHT
    from app.services import knowledge_answer as ka

    keys = ("llm_provider", "llm_model", "llm_reasoning_effort", "rag_llm_enabled",
            "rag_llm_timeout_seconds", "rag_llm_max_retries", "rag_top_k", "rag_candidates",
            "rag_rrf_k", "rag_neighbours", "rag_sentence_case_headings",
            "rag_max_answer_words", "rag_cache_ttl_seconds",
            # run 3
            "rag_answer_prompt", "rag_router_rules", "rag_extractive",
            "rag_total_deadline_seconds", "rag_prompt_top_k", "rag_max_excerpt_words")
    config = {k: getattr(settings, k, None) for k in keys}
    config["search_model_revision"] = Path(str(settings.search_model_path)).name
    config["prompt_version"] = ka.KnowledgeAnswerService.prompt_version()
    config["server_error_retry_min_seconds"] = ka.SERVER_ERROR_RETRY_MIN_SECONDS
    config["deadline_reserve_seconds"] = ka.DEADLINE_RESERVE_SECONDS
    config["min_model_seconds"] = ka.MIN_MODEL_SECONDS
    config["extractive_min_weight"] = MIN_WEIGHT
    return {k: (v if isinstance(v, (str, int, float, bool, type(None))) else str(v))
            for k, v in config.items()}


def git(*args: str) -> str:
    import subprocess

    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True,
                          check=True).stdout.strip()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Run the F6 guideline evaluation.")
    parser.add_argument("--db", required=True, choices=sorted(DATABASES))
    parser.add_argument("--split", required=True, choices=("dev", "test"))
    parser.add_argument("--no-llm", action="store_true", help="RAG_LLM_ENABLED=false baseline")
    parser.add_argument("--limit", type=int, help="first N items only (dev debugging)")
    parser.add_argument("--kind", choices=("ANSWERED", "NOT_COVERED", "OUT_OF_SCOPE"),
                        help="only items of this expected kind (dev diagnosis)")
    parser.add_argument("--ids", type=Path, help="only the item ids listed in this file, one "
                        "per line (run 3 dev subsets; refused with --split test)")
    parser.add_argument("--force", action="store_true", help="overwrite an existing test run")
    parser.add_argument("--items", type=Path, help="items file (default BB_DATA/…/"
                        "guideline_eval.jsonl; another file is for harness checks)")
    parser.add_argument("--out-dir", type=Path, help="results folder (default BB_DATA/…/results)")
    parser.add_argument("--tag", help="added to the output name, e.g. run2 → f6_test_full_run2")
    parser.add_argument("--app-at", help="refuse to run unless backend/app is identical to "
                        "this commit (git diff <sha> -- backend/app is empty)")
    parser.add_argument("--config-only", action="store_true",
                        help="print the run config (JSON) and exit; no model calls")
    args = parser.parse_args()
    if args.app_at:
        changed = git("diff", "--name-only", args.app_at, "--", "backend/app")
        if changed:
            print(f"backend/app differs from {args.app_at}: {changed.splitlines()}. Stopping.")
            return 1
    # Failure details (HTTP status, exception class, provider code; no text) on stdout.
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
    for name in ("app.ai.llm.structured", "app.services.knowledge_answer"):
        logging.getLogger(name).setLevel(logging.INFO)
    target = use_database(args.db)
    if args.no_llm:
        os.environ["RAG_LLM_ENABLED"] = "false"  # before settings load

    from uuid import UUID

    from sqlalchemy import text

    from app.ai.llm.provider import get_chat_model
    from app.ai.rag.scope import BrandScope
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.services.knowledge import default_encoder
    from app.services.knowledge_answer import KnowledgeAnswerService, TTLCache
    from scripts._llm_budget import LLMBudget

    config = run_config(settings)
    commit = git("rev-parse", "HEAD")
    if args.config_only:
        print(json.dumps({"commit": commit, "config": config}, indent=2))
        return 0
    base = Path(settings.bb_data) / "rag_eval"
    items = [json.loads(x) for x in (args.items or base / "guideline_eval.jsonl").read_text(
        encoding="utf-8").splitlines() if x.strip()]
    if args.ids and args.split == "test":
        print("--ids is for dev subsets; the test split is run whole. Stopping.")
        return 1
    wanted = ({x.strip() for x in args.ids.read_text(encoding="utf-8").splitlines() if x.strip()}
              if args.ids else None)
    items = [i for i in items if i["split"] == args.split
             and (args.kind is None or i["kind"] == args.kind)
             and (wanted is None or i["id"] in wanted)][: args.limit]
    run = "nollm" if args.no_llm else "full"
    tag = f"_{args.tag}" if args.tag else ""
    out = (args.out_dir or base / "results") / f"f6_{args.split}_{run}{tag}.jsonl"
    if args.split == "test" and out.exists() and not args.force:
        print(f"{out.name} exists: the test split is run once. Stopping.")
        return 1
    print(f"database={target} split={args.split} run={run}{tag} items={len(items)} "
          f"llm_enabled={settings.rag_llm_enabled} commit={commit[:10]} "
          f"app_at={args.app_at or '-'}")

    budget = LLMBudget(base / "llm_calls_f6.json", limit=F6_LLM_LIMIT,
                       per_minute=F6_PER_MINUTE, per_day=F6_LLM_PER_DAY)
    start = budget.used
    if settings.rag_llm_enabled and not budget.fits(len(items) * 2):
        print(f"Stopping: {len(items)} items may need up to {len(items) * 2} model requests; "
              f"left today {budget.left_today()} of {F6_LLM_PER_DAY}, in total "
              f"{budget.limit - budget.used} of {budget.limit}.")
        return 1
    model = None
    if settings.rag_llm_enabled:
        model = get_chat_model(settings.model_copy(update={
            "llm_timeout_seconds": settings.rag_llm_timeout_seconds,
            "llm_max_retries": settings.rag_llm_max_retries}),
            http_client=budget.http_client())
    encoder = default_encoder()
    if encoder is not None:
        encoder.query("warm up")
    db = SessionLocal()
    service = KnowledgeAnswerService(
        db, encoder, chat_model=model, cache=TTLCache(settings.rag_cache_ttl_seconds),
        before_llm_call=budget.before_call if model is not None else None, interactive=True)

    def cited_rows(ids: list[str]) -> dict[str, tuple[str, str]]:
        if not ids:
            return {}
        rows = db.execute(text("SELECT c.id::text, d.brand_profile_id::text, c.chunk_text "
                               "FROM document_chunks c JOIN documents d ON d.id = c.document_id "
                               "WHERE c.id::text = ANY(:ids)"), {"ids": ids}).all()
        db.rollback()
        return {r[0]: (r[1], r[2]) for r in rows}

    rows = []
    try:
        for n, item in enumerate(items, start=1):
            t = time.perf_counter()
            result = service.answer(item["question"], BrandScope(UUID(item["brand_profile_id"])))
            wall = (time.perf_counter() - t) * 1000
            rows.append(score_item(item, result, cited_rows(
                [c["chunk_id"] for c in result.citations]), wall))
            if n % 10 == 0:
                print(f"  {n}/{len(items)} done; model requests this run {budget.used - start}")
    finally:
        db.close()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                       encoding="utf-8")
    m = metrics(rows, llm_calls=budget.used - start)
    m["llm_calls_f6_total"] = budget.used
    m["llm_calls_f6_today"] = budget.used_today()
    m["pacing"] = {"max_requests_per_minute": F6_PER_MINUTE, "window": "sliding 60 s",
                   "wait_counted_in_latency": False,
                   "seconds_waited": round(budget.waited_seconds, 1)}
    m["commit"], m["app_at"], m["config"] = commit, args.app_at, config
    print_metrics(f"{args.split} / {run}", m)
    out.with_name(out.stem + "_summary.json").write_text(json.dumps(m, indent=2),
                                                         encoding="utf-8")
    print(f"\nmodel requests this run: {budget.used - start}; F6 total {budget.used}/"
          f"{budget.limit}; results: {out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
