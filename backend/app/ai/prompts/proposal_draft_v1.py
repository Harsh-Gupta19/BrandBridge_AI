"""proposal_draft_v1: the typed facts for a draft, the guideline excerpts, the output, the messages.

``ProposalFacts`` is the whole structured payload; names are on it because the message is
addressed and signed (task-required, Build Manual §11.1). Guideline excerpts come from the brand's
own documents through the RAG retriever and are sent delimited as reference data. Prompt text:
proposal_draft_v1.md.
"""

from __future__ import annotations

from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from app.ai.prompts.loader import system_prompt

PROMPT_VERSION = "proposal_draft_v1"
Sender = Literal["brand", "creator"]


class ProposalFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sender: Sender
    brand_name: str
    creator_name: str
    campaign_title: str
    deal_type: str | None = None
    deliverables: list[str] = []
    starts_on: str | None = None  # written out, "15 November 2026" (see long_date)
    ends_on: str | None = None
    payment_within_days: int | None = None
    creator_rates: list[str] = []  # "Instagram reel: ₹25,000"
    priced_deliverables: list[str] = []  # "3 x Instagram reel at ₹25,000 = ₹75,000"
    creator_ask_inr: int | None = None
    why_this_creator: list[str] = []  # the signals that added most (brand sender)
    brand_rules: list[str] = []


class Guideline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str  # "Brand guidelines, p. 4" (shown to the user, not sent to the model)
    text: str


class ProposalDraftOutput(BaseModel):
    subject: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=2000)


def facts_json(facts: ProposalFacts) -> str:
    return facts.model_dump_json(exclude_none=True, exclude_defaults=True, indent=1)


def guidelines_text(guidelines: list[Guideline]) -> str:
    return "\n\n".join(f"[{i}] {g.text}" for i, g in enumerate(guidelines, start=1))


def build_messages(facts: ProposalFacts, guidelines: list[Guideline]) -> list:
    reference = guidelines_text(guidelines) or "(none)"
    return [
        SystemMessage(content=system_prompt(PROMPT_VERSION)),
        HumanMessage(content=f"<facts>\n{facts_json(facts)}\n</facts>\n\n"
                             f"<guidelines>\n{reference}\n</guidelines>"),
    ]
