"""Task C quality check: the five chains on both Groq models, small and paced (run in the evening:
the calls count against the production Groq limits).

    cd backend
    python -m scripts.ops.ai_quality_check                      # plan only: no model call
    python -m scripts.ops.ai_quality_check --run                # 10 cases x 5 chains x 2 models
    python -m scripts.ops.ai_quality_check --run --models secondary --cases 5

Chains: explain_match_v1, proposal_draft_v1, agreement_draft_v1, campaign_parser_v1, brief
summary. Fixed fixtures written here (team-written synthetic facts with invented names; nothing
from the database). Per chain and model it reports:

- valid    structured output that validates (the chain's own schema)
- numbers  outputs whose numbers all appear in the facts (grounding_numbers.ungrounded_numbers,
           the check the services run); for the brief parser: its budget numbers in the brief
- names    outputs with no placeholder token left (BRAND_n / PERSON_n restored to the names)
- p50/p95  latency in ms

Models: LLM_FALLBACK_* (primary) and LLM_FALLBACK2_* (secondary), built with no SDK retries and
AI_CHAIN_TIMEOUT_SECONDS. Calls are paced to stay under AI_GROQ_TOKENS_PER_MINUTE per model.
Keys are never printed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Callable
from typing import Any
from unittest import mock

PLACEHOLDER = re.compile(r"\b(?:BRAND|PERSON)_\d+\b")
BRANDS = ["Aurum Foods", "Kesar Skincare", "Trailhead Gear", "Nimbu Beverages", "Lumen Audio",
          "Saffron Threads", "Peak Protein", "Monsoon Home", "Bindu Jewels", "Orbit Mobile"]
CREATORS = ["Kabita Rao", "Arjun Mehta", "Sana Qureshi", "Vikram Iyer", "Meera Pillai",
            "Rohan Das", "Ishita Sen", "Kabir Malhotra", "Tara Joshi", "Neel Kapoor"]
CHAINS = ("explain_match_v1", "proposal_draft_v1", "agreement_draft_v1", "campaign_parser_v1",
          "brief_summary_v1")


def percentile(values: list[float], q: float) -> float | None:
    from scripts.evaluate_ai_chains import percentile as _p

    return _p(values, q)


def strings_of(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings_of(v)]
    if isinstance(value, list | tuple):
        return [s for v in value for s in strings_of(v)]
    return []


def cases(i: int) -> dict[str, dict[str, Any]]:
    """The i-th fixture of every chain (0..9): the chain's inputs, the facts text the numbers are
    checked against and the names hidden from the model."""
    from app.ai.prompts.brief_summary_v1 import BriefFacts
    from app.ai.prompts.explain_match_v1 import (
        CampaignFacts,
        Flag,
        MatchEvidence,
        PriceFacts,
        Scores,
        Signal,
    )
    from app.ai.prompts.proposal_draft_v1 import Guideline, ProposalFacts

    brand, creator = BRANDS[i], CREATORS[i]
    ask, budget, days = 18_000 + 2_500 * i, 30_000 + 1_000 * i, 15 + i
    last = min(1 + i + days, 31)
    starts, ends = f"{1 + i} December 2026", f"{last} December 2026"
    deliverables = [f"{1 + i % 3} x Instagram reel", "1 x Instagram story"]
    evidence = MatchEvidence(
        reader="brand" if i % 2 == 0 else "creator",
        status="eligible" if i % 3 else "needs review",
        scores=Scores(overall_pct=60 + i * 3, brand_side_pct=58 + i * 3 if i % 2 == 0 else None,
                      creator_side_pct=62 + i * 2),
        campaign=CampaignFacts(objective="AWARENESS", deal_type="PAID", deliverables=deliverables,
                               content_types=["REEL", "STORY"], starts_on=starts, ends_on=ends),
        signals=[Signal(side="brand", name="Budget fit", value_pct=70 + i * 2),
                 Signal(side="creator", name="Category preference", value_pct=80 - i)],
        passed_rules=["GEOGRAPHY", "PLATFORM", "BUDGET"],
        review_flags=[] if i % 3 else [Flag(rule="AVAILABILITY",
                                            detail=f"blocked {i + 2} of {days} days")],
        price=PriceFacts(band="within budget", creator_ask_inr=ask,
                         budget_per_creator_inr=budget if i % 2 == 0 else None),
        content_fit="skincare routines and product reviews")
    proposal = ProposalFacts(
        sender="brand" if i % 2 == 0 else "creator", brand_name=brand, creator_name=creator,
        campaign_title=f"Winter launch {i + 1}", deal_type="PAID", deliverables=deliverables,
        starts_on=starts, ends_on=ends, payment_within_days=30,
        creator_rates=[f"Instagram reel: ₹{ask:,}"],
        priced_deliverables=[f"{1 + i % 3} x Instagram reel at ₹{ask:,} = "
                             f"₹{ask * (1 + i % 3):,}"],
        creator_ask_inr=ask, why_this_creator=["Budget fit 90 %", "Audience in Mumbai 41 %"],
        brand_rules=["No competitor products in the same post"])
    guidelines = [Guideline(source="Brand guidelines, p. 2",
                            text=f"Mention {brand} in the first 3 seconds; use #{brand.split()[0]}")]
    clauses = [f"The creator delivers {deliverables[0]} between {starts} and {ends}.",
               f"{brand} pays ₹{ask * (1 + i % 3):,} within 30 days of go-live.",
               "Content stays live for at least 90 days."]
    brief = (f"{brand} is launching a winter range. We want {deliverables[0]} and one story from "
             f"creators in Mumbai and Pune, go-live {1 + i} Dec 2026 to {last} Dec 2026. "
             f"Budget ₹{budget - 10_000:,} to ₹{budget:,} per creator, paid within 30 days. "
             "No competitor products; Hindi or English.")
    summary = BriefFacts(brief=brief, deal_type="PAID", deliverables=deliverables,
                         content_types=["REEL", "STORY"], starts_on=starts, ends_on=ends,
                         budget_per_creator_inr=budget, payment_terms_days=30,
                         languages=["Hindi", "English"], rules=["No competitor products"])
    names = {"brands": [brand], "people": [creator]}
    return {
        "explain_match_v1": {"inputs": {"evidence": evidence},
                             "facts": evidence.model_dump_json(), "names": names},
        "proposal_draft_v1": {"inputs": {"facts": proposal, "guidelines": guidelines},
                              "facts": proposal.model_dump_json()
                              + json.dumps([g.text for g in guidelines]), "names": names},
        "agreement_draft_v1": {"inputs": {"clauses": clauses,
                                          "guidelines": [g.text for g in guidelines]},
                               "facts": " ".join(clauses + [g.text for g in guidelines]),
                               "names": names},
        "campaign_parser_v1": {"inputs": {"brief": brief, "platforms": ["INSTAGRAM"],
                                          "deliverables": ["reel", "story"],
                                          "category_ids": ["beauty_and_personal_care"]},
                               "facts": brief, "names": names},
        "brief_summary_v1": {"inputs": {"facts": summary}, "facts": summary.model_dump_json(),
                             "names": names},
    }


def call(chain: str, case: dict[str, Any], model: Any):
    from app.ai.chains.agreement_draft import draft_agreement
    from app.ai.chains.brief_summary import summarise_brief
    from app.ai.chains.campaign_parser import parse_campaign_brief
    from app.ai.chains.explain_match import explain_match
    from app.ai.chains.proposal_draft import draft_proposal
    from app.ai.routing import Placeholders

    names = Placeholders.build(**case["names"])
    inputs = case["inputs"]
    if chain == "explain_match_v1":
        return explain_match(inputs["evidence"], placeholders=names, model=model)
    if chain == "proposal_draft_v1":
        return draft_proposal(inputs["facts"], inputs["guidelines"], placeholders=names,
                              model=model)
    if chain == "agreement_draft_v1":
        return draft_agreement(inputs["clauses"], inputs["guidelines"], placeholders=names,
                               model=model)
    if chain == "campaign_parser_v1":
        return parse_campaign_brief(inputs["brief"], platforms=inputs["platforms"],
                                    deliverables=inputs["deliverables"],
                                    category_ids=inputs["category_ids"], placeholders=names,
                                    model=model)
    return summarise_brief(inputs["facts"], placeholders=names, model=model)


def numbers_ok(chain: str, output: Any, facts: str) -> bool:
    from app.ai.chains.grounding_numbers import ungrounded_numbers

    if chain == "campaign_parser_v1":
        budget = [b for b in (output.budget_min, output.budget_max) if b is not None]
        return not ungrounded_numbers(" ".join(f"₹{round(b):,}" for b in budget), facts)
    return not ungrounded_numbers(" ".join(strings_of(output.model_dump(mode="json"))), facts)


def models(which: str) -> dict[str, Callable[[], Any]]:
    from app.ai.chains.base import chain_fallback2_model, chain_fallback_model
    from app.ai.llm.provider import fallback2_info, fallback_info

    out = {}
    if which in ("primary", "both"):
        out[f"primary {fallback_info()['model']}"] = (lambda: chain_fallback_model(retries=0),
                                                       fallback_info)
    if which in ("secondary", "both"):
        out[f"secondary {fallback2_info()['model']}"] = (lambda: chain_fallback2_model(retries=0),
                                                          fallback2_info)
    return out


def run(args, out: Callable[[str], None] = print,
        sleep: Callable[[float], None] = time.sleep) -> int:
    from app.ai.llm.rate_guard import RateGuard, estimate_tokens
    from app.core.config import get_settings

    cfg = get_settings()
    n = max(1, min(10, args.cases))
    chosen = models(args.models)
    estimate = 0
    for chain in CHAINS:
        estimate += sum(estimate_tokens([cases(i)[chain]["facts"]], cfg.ai_chain_max_tokens)
                        for i in range(n))
    out(f"plan: {len(CHAINS)} chains x {n} cases x {len(chosen)} model(s) = "
        f"{len(CHAINS) * n * len(chosen)} calls; at most ~{estimate * len(chosen):,} tokens "
        f"(budget estimate); paced under {cfg.ai_groq_tokens_per_minute:,} tokens/min per model")
    for label in chosen:
        out(f"  model: {label}")
    if not args.run:
        out("plan only: nothing was called. Add --run (in the evening) to call the models.")
        return 0
    guard = RateGuard()
    report: dict[str, Any] = {}
    for label, (build, info) in chosen.items():
        model = build()
        if model is None:
            out(f"{label}: not configured (LLM_FALLBACK*_* settings); skipped")
            continue
        # An injected model goes through run_chain, which names the call after the main (Gemini)
        # model. Name it after the model under test so stats and the structured-output method
        # cache belong to it (production's run_ordered passes each slot's own info).
        patcher = mock.patch("app.ai.chains.base.model_info", info)
        patcher.start()
        key = label
        for chain in CHAINS:
            rows = []
            for i in range(n):
                case = cases(i)[chain]
                need = estimate_tokens([case["facts"]], cfg.ai_chain_max_tokens)
                while not guard.reserve(key, need, cfg.ai_groq_tokens_per_minute):
                    sleep(5)
                started = time.perf_counter()
                result = call(chain, case, model)
                ms = (time.perf_counter() - started) * 1000
                guard.settle(key, need, result.stats.input_tokens + result.stats.output_tokens)
                ok = result.ok
                text = " ".join(strings_of(result.output.model_dump(mode="json"))) if ok else ""
                rows.append({"ok": ok, "failure": result.failure, "ms": ms,
                             "numbers": ok and numbers_ok(chain, result.output, case["facts"]),
                             "names": ok and not PLACEHOLDER.search(text),
                             "tokens": result.stats.input_tokens + result.stats.output_tokens})
            valid = [r for r in rows if r["ok"]]
            report[f"{label} | {chain}"] = {
                "valid_pct": round(100 * len(valid) / n),
                "numbers_pct": round(100 * sum(r["numbers"] for r in rows) / max(len(valid), 1)),
                "names_pct": round(100 * sum(r["names"] for r in rows) / max(len(valid), 1)),
                "p50_ms": percentile([r["ms"] for r in rows], 50),
                "p95_ms": percentile([r["ms"] for r in rows], 95),
                "failures": sorted({r["failure"] for r in rows if r["failure"]}),
                "tokens": sum(r["tokens"] for r in rows)}
            out(f"{label} | {chain}: {json.dumps(report[f'{label} | {chain}'])}")
        patcher.stop()
    out(json.dumps(report, indent=1, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m scripts.ops.ai_quality_check",
                                description=__doc__.split("\n\n")[0])
    p.add_argument("--run", action="store_true", help="call the models (else: plan only)")
    p.add_argument("--models", choices=("primary", "secondary", "both"), default="both")
    p.add_argument("--cases", type=int, default=10, help="cases per chain (1-10)")
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
