"""POST /knowledge/ask (docs/rag/README.md §16)."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class KnowledgeAskIn(BaseModel):
    question: Question
    campaign_id: UUID | None = None
    product_id: UUID | None = None
    # B4: continue a saved thread (RAG_CONVERSATIONS_ENABLED); omitted starts a new one. Ignored
    # while the feature is off.
    conversation_id: UUID | None = None


class KnowledgeCitationOut(BaseModel):
    document_id: UUID
    title: str
    section_title: str | None
    page_from: int | None
    page_to: int | None
    snippet: str = Field(max_length=200, description="From a chunk the caller may see")
    source_kind: Literal["DOCUMENT", "AI_SAMPLE_GUIDELINE"] = Field(
        default="DOCUMENT",
        description="AI_SAMPLE_GUIDELINE: a sample guideline written by BrandBridge AI, not "
                    "issued by the brand")


class KnowledgeAnswerOut(BaseModel):
    status: Literal["ANSWERED", "NOT_COVERED", "OUT_OF_SCOPE"]
    answer: str
    route: Literal["SEARCH", "OPPORTUNITIES"] | None
    target: Literal["search", "opportunities"] | None = Field(
        description="The page that can help instead, for marketplace questions")
    fallback: Literal["none", "extractive", "search_only"]
    language: Literal["en", "hi", "hinglish"]
    citations: list[KnowledgeCitationOut]
    disclaimer: str | None = Field(
        default=None,
        description="Set only when a cited source is an AI sample guideline: 'Based on a "
                    "sample guideline written by BrandBridge AI. Not issued by <brand>.'")
    # B4: the thread this answer was saved in; None while RAG_CONVERSATIONS_ENABLED is off.
    conversation_id: UUID | None = None
    cache_hit: bool
    prompt_version: str
    latency_ms: int
