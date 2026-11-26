"""Evaluate the LangChain chains (Build Manual §10.2: "Are explanations trustworthy?", "Is it
practical?"). Read-only: nothing is stored, logged or committed; the session is rolled back.

    python -m scripts.evaluate_ai_chains explanations --campaign <id> [--limit 20]
        For the campaign's top stored matches (brand view): how often the model's text passed the
        number check, the hallucinated-number count (texts with a number not in the facts),
        fallback rate by reason, and p50 / p95 latency.

    python -m scripts.evaluate_ai_chains briefs --file tests/fixtures/ai/briefs_sample.json
        Per brief: the parser's checked suggestions against the expected fields; field accuracy,
        numbers rejected by the check, fallback rate and latency. The file is a JSON list of
        {"id", "brief", "platforms", "deliverables", "expected": {field: value}}.

Prints one JSON report. Uses DATABASE_URL (never printed) and the LLM_* / AI_* settings; run
it against a local copy, never against Supabase for a big --limit (each item is a model call).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0-100) of the latencies; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, min(len(ordered), math.ceil(q / 100 * len(ordered))))
    return round(ordered[rank - 1], 1)


def latency_summary(latencies_ms: list[float]) -> dict[str, Any]:
    return {"n": len(latencies_ms), "p50_ms": percentile(latencies_ms, 50),
            "p95_ms": percentile(latencies_ms, 95)}


def same(expected: Any, got: Any) -> bool:
    """A field is right when it equals the expected value (lists compared as sets)."""
    if isinstance(expected, list):
        return isinstance(got, list) and {str(x).lower() for x in expected} == {
            str(x).lower() for x in got}
    if isinstance(expected, (int, float)) and isinstance(got, (int, float)):
        return abs(float(expected) - float(got)) < 0.5
    return str(expected).lower() == str(got).lower()


def score_brief(expected: dict[str, Any], suggestions: dict[str, Any]) -> dict[str, int]:
    right = sum(1 for field, value in expected.items()
                if field in suggestions and same(value, suggestions[field]))
    wrong = sum(1 for field, value in expected.items()
                if field in suggestions and not same(value, suggestions[field]))
    extra = sum(1 for field in suggestions if field not in expected)
    return {"expected": len(expected), "right": right, "wrong": wrong,
            "missed": len(expected) - right - wrong, "extra": extra}


def evaluate_explanations(campaign_id: UUID, limit: int) -> dict[str, Any]:
    from app.ai.chains.explain_match import explain_match
    from app.ai.chains.grounding_numbers import ungrounded_numbers
    from app.ai.prompts.explain_match_v1 import PROMPT_VERSION, facts_json
    from app.database.session import SessionLocal
    from app.repositories.brand_repo import BrandRepository
    from app.repositories.campaign_repo import CampaignRepository
    from app.services.discovery import DiscoveryService
    from app.services.match_explanation import match_evidence

    db = SessionLocal()
    try:
        campaign = CampaignRepository(db).get(campaign_id)
        brand = BrandRepository(db).get(campaign.brand_profile_id) if campaign else None
        if brand is None:
            raise SystemExit("Campaign not found.")
        actor = SimpleNamespace(id=brand.user_id)
        discovery = DiscoveryService(db)
        page = discovery.recommendations(campaign_id, actor, limit=limit)
        outcomes, latencies, hallucinated = Counter(), [], 0
        for item in page.items:
            detail = discovery.match_detail(campaign_id, item.creator_id, actor)
            facts = match_evidence(detail)
            started = time.perf_counter()
            run = explain_match(facts)
            latencies.append((time.perf_counter() - started) * 1000)
            if run.output is None:
                outcomes[f"fallback:{run.failure}"] += 1
                continue
            text = " ".join([run.output.summary, *run.output.strengths, *run.output.watch_outs])
            if ungrounded_numbers(text, facts_json(facts)):
                hallucinated += 1
                outcomes["fallback:ungrounded"] += 1
            else:
                outcomes["ai"] += 1
        total = sum(outcomes.values())
        return {"task": "explanations", "prompt_version": PROMPT_VERSION,
                "campaign_id": str(campaign_id), "items": total, "outcomes": dict(outcomes),
                "hallucinated_number_texts": hallucinated,
                "fallback_rate": round(1 - outcomes["ai"] / total, 3) if total else None,
                "latency": latency_summary(latencies)}
    finally:
        db.rollback()
        db.close()


def evaluate_briefs(path: Path) -> dict[str, Any]:
    from app.ai.chains.campaign_parser import parse_campaign_brief
    from app.ai.prompts.campaign_parser_v1 import PROMPT_VERSION
    from app.core import taxonomy
    from app.services.brief_parse import check_draft

    cases = json.loads(path.read_text(encoding="utf-8"))
    category_ids = taxonomy.ids("category")
    totals, outcomes, latencies, rejected, per_case = Counter(), Counter(), [], 0, []
    for case in cases:
        started = time.perf_counter()
        run = parse_campaign_brief(case["brief"], platforms=case.get("platforms", []),
                                   deliverables=case.get("deliverables", []),
                                   category_ids=sorted(category_ids))
        latencies.append((time.perf_counter() - started) * 1000)
        if run.output is None:
            outcomes[f"fallback:{run.failure}"] += 1
            score = score_brief(case["expected"], {})
        else:
            outcomes["ai"] += 1
            suggestions, _texts, violations = check_draft(run.output, case["brief"],
                                                          category_ids)
            rejected += len(violations)
            score = score_brief(case["expected"], {s.field: s.value for s in suggestions})
        totals.update(score)
        per_case.append({"id": case.get("id"), **score})
    return {"task": "briefs", "prompt_version": PROMPT_VERSION, "cases": len(cases),
            "outcomes": dict(outcomes),
            "field_accuracy": round(totals["right"] / totals["expected"], 3)
            if totals["expected"] else None,
            "fields": dict(totals), "cases_with_rejected_values": rejected,
            "latency": latency_summary(latencies), "per_case": per_case}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="task", required=True)
    e = sub.add_parser("explanations")
    e.add_argument("--campaign", type=UUID, required=True)
    e.add_argument("--limit", type=int, default=20)
    b = sub.add_parser("briefs")
    b.add_argument("--file", type=Path, required=True)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.task == "explanations":
        report = evaluate_explanations(args.campaign, max(1, min(args.limit, 200)))
    else:
        report = evaluate_briefs(args.file)
    json.dump(report, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
