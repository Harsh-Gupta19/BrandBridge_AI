"""explain_match_v1: the typed facts the model may see, its output, and the messages.

``MatchEvidence`` is the whole prompt payload (Build Manual §11.1 "typed prompt payloads — if it
is not on the MatchEvidence model, it cannot be sent"): scores as whole percents, the signals and
rules of the viewer's side, review flags, price, evidence values, what is missing, and when the
match was computed. It never carries names, ids or database rows. Prompt text:
explain_match_v1.md.
"""

from __future__ import annotations

from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from app.ai.prompts.loader import system_prompt

PROMPT_VERSION = "explain_match_v1"
Reader = Literal["brand", "creator"]


class _Facts(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Scores(_Facts):
    overall_pct: int
    brand_side_pct: int | None = None  # the brand's view only
    creator_side_pct: int


class Signal(_Facts):
    side: Reader
    name: str  # "Budget fit"
    value_pct: int
    note: str | None = None


class Flag(_Facts):
    rule: str
    detail: str | None = None


class EvidenceFact(_Facts):
    kind: str
    label: str
    value: str | None = None


class CampaignFacts(_Facts):
    objective: str | None = None
    deal_type: str | None = None
    deliverables: list[str] = []
    content_types: list[str] = []
    starts_on: str | None = None  # written out, "15 November 2026" (see long_date)
    ends_on: str | None = None


class PriceFacts(_Facts):
    band: str | None = None
    creator_ask_inr: int | None = None
    budget_per_creator_inr: int | None = None  # the brand's view only


class MatchEvidence(_Facts):
    reader: Reader
    status: Literal["eligible", "needs review"]
    scores: Scores
    campaign: CampaignFacts
    signals: list[Signal] = []
    passed_rules: list[str] = []
    review_flags: list[Flag] = []
    price: PriceFacts
    evidence: list[EvidenceFact] = []
    content_fit: str | None = None
    missing: list[str] = []
    computed_on: str | None = None


class ExplanationOutput(BaseModel):
    summary: str = Field(min_length=1, max_length=500)
    strengths: list[str] = Field(default_factory=list, max_length=3)
    watch_outs: list[str] = Field(default_factory=list, max_length=3)


def facts_json(evidence: MatchEvidence) -> str:
    return evidence.model_dump_json(exclude_none=True, exclude_defaults=True, indent=1)


def build_messages(evidence: MatchEvidence) -> list:
    return [
        SystemMessage(content=system_prompt(PROMPT_VERSION)),
        HumanMessage(content=f"<facts>\n{facts_json(evidence)}\n</facts>"),
    ]
