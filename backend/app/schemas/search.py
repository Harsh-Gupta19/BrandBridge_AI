"""Pydantic models for global search (step 13).

One query, four groups (creators, campaigns, brands, products). Each hit says why it is there:
``name`` (the words matched a name, title or handle) or ``similar`` (the meaning matched, by
cosine similarity between the query vector and the stored representation). Scores are only
comparable within a group, so the groups are ranked separately and never merged.

Layer rule: must not import SQLAlchemy models.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

SearchKind = Literal["creators", "campaigns", "brands", "products"]
SEARCH_KINDS: tuple[str, ...] = ("creators", "campaigns", "brands", "products")


class SearchHitOut(BaseModel):
    kind: str
    id: UUID
    title: str
    subtitle: str | None
    reason: Literal["name", "similar"]
    similarity: float | None  # cosine, for "similar" hits
    tags: list[str]  # categories, platforms or topics worth showing on the row
    brand_id: UUID | None  # campaigns and products: their brand
    campaign_id: UUID | None  # brands: a published campaign to open the brand view through


class SearchOut(BaseModel):
    query: str
    groups: dict[str, list[SearchHitOut]]
    semantic: bool  # False when the encoder is not installed: name matches only
    encoder: str | None
    latency_ms: int
