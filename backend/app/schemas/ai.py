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
    summary: str
    strengths: list[str] = []
    watch_outs: list[str] = []
    source: TextSource
    # Plain-language reason the template was used (no technical detail); None when source is ai.
    note: str | None = None
    prompt_version: str
    # True when the text was read from match_explanations (written once per match and viewer).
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
