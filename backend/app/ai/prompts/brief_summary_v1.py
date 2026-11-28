"""brief_summary_v1: the typed facts the model may see, its output, and the messages.

``BriefFacts`` is the whole prompt payload for B12 "The brief in short": the brief as the brand
wrote it and the campaign's confirmed terms (deliverables, dates, budget, deal type, languages,
rules). It never carries ids or database rows; brand and creator names are replaced by
placeholders before the call. Prompt text: brief_summary_v1.md.
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from app.ai.prompts.loader import system_prompt

PROMPT_VERSION = "brief_summary_v1"
MAX_BRIEF_CHARS = 4000
MAX_POINTS = 4


class BriefFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brief: str
    deal_type: str | None = None
    deliverables: list[str] = []
    content_types: list[str] = []
    starts_on: str | None = None  # written out, "15 November 2026" (see long_date)
    ends_on: str | None = None
    budget_per_creator_inr: int | None = None
    payment_terms_days: int | None = None
    languages: list[str] = []
    rules: list[str] = []


class BriefSummaryOutput(BaseModel):
    """B12 "The brief in short": a few plain points, each one line."""

    points: list[str] = Field(min_length=1, max_length=MAX_POINTS)


def facts_json(facts: BriefFacts) -> str:
    return facts.model_dump_json(exclude_none=True, exclude_defaults=True, indent=1)


def build_messages(facts: BriefFacts) -> list:
    return [
        SystemMessage(content=system_prompt(PROMPT_VERSION)),
        HumanMessage(content=f"<facts>\n{facts_json(facts)}\n</facts>"),
    ]
