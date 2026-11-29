"""Pydantic v2 request/response models for the LangChain chain endpoints.

``source`` says who wrote the text: ``ai`` (the model, checked in code) or ``template`` (plain
code, used when the model is off, fails or returns a number that is not in the facts).
``run_id`` is the ai_execution_logs row of the call (``GET /ai/runs/{run_id}``).

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

TextSource = Literal["ai", "template"]


class MatchExplanationOut(BaseModel):
    """E02 "In a sentence". ``source`` template means the model's sentence was not shown (off,
    failed, or a number did not check out): E02 then shows the evidence list only."""

    summary: str
    # How many numbers in the sentence were checked against the facts (E02 "N numbers checked").
    numbers_checked: int = 0
    source: TextSource
    # Plain-language reason the model's sentence is not shown; None when source is ai.
    note: str | None = None
    prompt_version: str
    # True when the cached text for this match row and viewer was reused (Build Manual F9).
    cache_hit: bool = False
    run_id: UUID | None = None


class BriefSummaryOut(BaseModel):
    """B12 "The brief in short". ``source`` template means no points are shown (off, failed, no
    brief, or a number did not check out): B12 then shows the brief word for word only."""

    points: list[str] = []
    numbers_checked: int = 0
    source: TextSource
    note: str | None = None
    prompt_version: str
    cache_hit: bool = False
    run_id: UUID | None = None


class ProposalDraftIn(BaseModel):
    campaign_id: UUID
    creator_id: UUID


class ProposalDraftOut(BaseModel):
    sender: Literal["brand", "creator"]
    subject: str
    message: str
    source: TextSource
    note: str | None = None
    prompt_version: str
    # The brand documents the draft drew on ("Brand guidelines, p. 4"); empty when none.
    guideline_sources: list[str] = []
    # The draft is only text for the sender to edit; nothing is saved or sent.
    sent: Literal[False] = False
    run_id: UUID | None = None


class BriefSuggestion(BaseModel):
    """One field the model read in the brief, checked in code, for the brand to use or ignore."""

    field: str
    value: Any
    confidence: float
    sure: bool  # confidence >= 0.7; otherwise the screen says "Please check"
    quote: str | None = None


class BriefDraftOut(BaseModel):
    campaign_id: UUID
    parser_version: str
    # Always true: a draft never becomes a requirement until the brand confirms D08.
    requires_confirmation: Literal[True] = True
    suggestions: list[BriefSuggestion] = []
    target_audience: str | None = None
    key_messages: list[str] = []
    unmapped_text: list[str] = []
    ai_used: bool
    note: str | None = None
    run_id: UUID | None = None


class AIRunOut(BaseModel):
    """One AI call as logged in ai_execution_logs: no prompt, input or answer text."""

    id: UUID
    workflow_type: str
    status: str  # OK | FALLBACK
    fallback: bool
    error_category: str | None = None
    prompt_version: str | None = None
    model: str | None = None
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost: float | None = None
    cache_hit: bool | None = None
    violations: list[str] = []
    correlation_id: str | None = None
    created_at: datetime
