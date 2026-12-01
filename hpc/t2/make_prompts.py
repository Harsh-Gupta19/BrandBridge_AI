"""Build the synthetic prompt sets for bench.py (HPC Topic 2, P6 / P8).

Run from the repository root with the backend virtualenv:

    backend/.venv/bin/python hpc/t2/make_prompts.py

Writes ``hpc/t2/prompts/``:

- ``rag_prompts.jsonl``   OpenAI chat bodies made with the app's real RAG prompt
  (``knowledge_answer_v1.build_messages``) and its JSON schema;
- ``chain_prompts.jsonl`` the same for the explain, agreement and brief-parser chains;
- ``api_rag.jsonl``       ``POST /api/v1/knowledge/ask`` requests for the local API.

Everything is invented (products, brands, numbers): **no real creator or brand data**, so the
files can go to Kaggle (P8) or Groq. Deterministic: the same files every run.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from langchain_core.messages import BaseMessage  # noqa: E402

from app.ai.prompts import (  # noqa: E402
    agreement_draft_v1,
    campaign_parser_v1,
    explain_match_v1,
    knowledge_answer_v1,
)

OUT = ROOT / "hpc" / "t2" / "prompts"

PRODUCTS = [
    ("Aurum Millet Bar", "A 40 g bar costs ₹45; a box of 6 costs ₹249. Made with ragi and jaggery. "
     "Tag @aurumfoods and use #AurumMillet in every paid post."),
    ("Breeze Linen Shirt", "Pure linen, sizes S to XXL. Machine wash cold, do not tumble dry. "
     "Price ₹1,899. Show the shirt in natural light; no filters on the fabric colour."),
    ("Glow SPF 50 Sunscreen", "SPF 50 PA++++, 50 ml for ₹549. Apply 15 minutes before going out. "
     "Do not claim it treats acne. Mention it is fragrance free."),
    ("Trailblaze Running Shoe", "Weight 245 g per shoe. Price ₹6,499. Two colours: ember and slate. "
     "Videos must show a real run outdoors, at least 30 seconds."),
    ("Brewhouse Cold Coffee", "250 ml can, 120 mg caffeine, ₹99. Not for children. Creators must "
     "say 'contains caffeine' in the first 5 seconds of a reel."),
]
QUESTIONS = [
    "How much does it cost?", "What must I say or tag in a paid post?",
    "Is there anything I am not allowed to claim?", "What are the key product facts?",
]
BRIEFS = [
    "Launch our new millet snack bar with Instagram reels in Bengaluru and Pune. Budget "
    "₹40,000 to ₹60,000 per creator, food and fitness creators with 20k+ followers.",
    "Summer linen campaign: 3 YouTube shorts and 2 Instagram stories per creator, English and "
    "Hindi, audience 22 to 35, Delhi NCR and Mumbai, starts 1 December 2026.",
    "Cold coffee awareness for college students. Reels only, 10k to 100k followers, Hinglish, "
    "max rate ₹25,000. Must mention caffeine content.",
]
CLAUSES = [
    "1. Parties. The brand and the creator agree to this collaboration.",
    "2. Deliverables. 2 x Instagram reel and 3 x Instagram story as listed in the proposal.",
    "3. Payment. ₹45,000 paid within 15 days of the last approved deliverable.",
    "4. Approval. The brand reviews each draft within 3 working days.",
    "5. Disclosure. Every post is marked as a paid partnership.",
    "6. Usage. The brand may reshare the content on its own channels for 90 days.",
]


def openai_messages(messages: list[BaseMessage]) -> list[dict[str, str]]:
    roles = {"system": "system", "human": "user", "ai": "assistant"}
    return [{"role": roles[m.type], "content": m.content} for m in messages]


def json_schema_format(schema: Any) -> dict[str, Any]:
    """The ``response_format`` LangChain sends for ``with_structured_output(method="json_schema")``."""
    return {"type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema(),
                            "strict": False}}


def body(item: str, messages: list[BaseMessage], schema: Any, max_tokens: int) -> dict[str, Any]:
    return {"item": item, "messages": openai_messages(messages),
            "response_format": json_schema_format(schema), "max_tokens": max_tokens,
            "temperature": 0}


def rag_rows() -> list[dict[str, Any]]:
    rows = []
    for product, facts in PRODUCTS:
        sentences = [s.strip() + "." for s in facts.split(". ") if s.strip()]
        excerpts = [(f"c{i}", product, section, i, i, f"{product} — {section}: {text}")
                    for i, (section, text) in enumerate(
                        zip(["Overview", "Usage", "Rules", "Price"], sentences, strict=False),
                        start=1)]
        for question in QUESTIONS:
            messages = knowledge_answer_v1.build_messages(question, excerpts)
            rows.append(body("rag", messages, knowledge_answer_v1.AnswerOutput, 400))
    return rows


def explain_rows() -> list[dict[str, Any]]:
    rows = []
    for i, overall in enumerate((72, 81, 64, 90)):
        evidence = explain_match_v1.MatchEvidence(
            reader="brand" if i % 2 == 0 else "creator",
            status="eligible" if overall >= 70 else "needs review",
            scores=explain_match_v1.Scores(overall_pct=overall, brand_side_pct=overall - 2
                                           if i % 2 == 0 else None,
                                           creator_side_pct=overall + 3),
            campaign=explain_match_v1.CampaignFacts(
                objective="Awareness", deal_type="Paid", deliverables=["2 x Instagram reel"],
                content_types=["Reel"], starts_on="1 December 2026", ends_on="31 January 2027"),
            signals=[explain_match_v1.Signal(side="brand" if i % 2 == 0 else "creator",
                                             name=name, value_pct=value)
                     for name, value in (("Budget fit", 90 - i), ("Reach fit", 70 + i),
                                         ("Category fit", 60 + 2 * i))],
            passed_rules=["Platform", "Budget"],
            review_flags=[] if overall >= 70 else [explain_match_v1.Flag(
                rule="Availability", detail="available from 5 January")],
            price=explain_match_v1.PriceFacts(band="mid", creator_ask_inr=25_000 + 1000 * i,
                                              budget_per_creator_inr=40_000
                                              if i % 2 == 0 else None),
            missing=["Engagement (no engagement data)"], computed_on="26 November 2026")
        rows.append(body("explain", explain_match_v1.build_messages(evidence),
                         explain_match_v1.ExplanationOutput, 1200))
    return rows


def chain_rows() -> list[dict[str, Any]]:
    rows = explain_rows()
    for brief in BRIEFS:
        messages = campaign_parser_v1.build_messages(
            brief, platforms=["INSTAGRAM", "YOUTUBE"], deliverables=["REEL", "STORY", "SHORT"],
            category_ids=["food", "fitness", "fashion", "beauty"])
        rows.append(body("brief_parser", messages, campaign_parser_v1.BriefDraftOutput, 1200))
    for n in (4, 5, 6):
        rows.append(body("agreement", agreement_draft_v1.build_messages(CLAUSES[:n], []),
                         agreement_draft_v1.AgreementDraftOutput, 1200))
    return rows


def api_rows() -> list[dict[str, Any]]:
    return [{"item": "rag_api", "method": "POST", "path": "/api/v1/knowledge/ask",
             "json": {"question": f"{q} ({product})"}}
            for product, _ in PRODUCTS for q in QUESTIONS]


def write(name: str, rows: list[dict[str, Any]]) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                    encoding="utf-8")
    return path


def main() -> None:
    for name, rows in (("rag_prompts.jsonl", rag_rows()), ("chain_prompts.jsonl", chain_rows()),
                       ("api_rag.jsonl", api_rows())):
        path = write(name, rows)
        chars = [sum(len(m["content"]) for m in r.get("messages", [])) for r in rows]
        avg = sum(chars) // max(1, len(chars))
        print(f"{path.relative_to(ROOT)}: {len(rows)} rows, ~{avg // 4} prompt tokens each")


if __name__ == "__main__":
    main()
