"""Saved Ask conversations (B4): the thread list and one thread's history."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.knowledge import KnowledgeCitationOut


class ConversationOut(BaseModel):
    conversation_id: UUID
    title: str  # the thread's first question
    campaign_id: UUID | None  # the campaign it was started in (None: not about one campaign)
    message_count: int
    created_at: datetime
    updated_at: datetime


class ConversationsPage(BaseModel):
    items: list[ConversationOut]
    total: int
    limit: int
    offset: int


class ConversationMessageOut(BaseModel):
    """One question and its answer as they were shown (label and source_kind included)."""

    id: UUID
    question: str
    answer: str
    status: Literal["ANSWERED", "NOT_COVERED", "OUT_OF_SCOPE"]
    campaign_id: UUID | None
    product_id: UUID | None
    citations: list[KnowledgeCitationOut]
    disclaimer: str | None
    created_at: datetime


class ConversationHistoryOut(BaseModel):
    conversation_id: UUID
    title: str
    messages: list[ConversationMessageOut]
