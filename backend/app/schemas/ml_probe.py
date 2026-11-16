"""Pydantic v2 models for the dev-only ML probes (POST /ml/category-probe).

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field


class CategoryProbeRequest(BaseModel):
    text: str = Field(min_length=3, max_length=5000, description="A bio or a post, any language")
    neighbours: int = Field(default=15, ge=1, le=50, description="Creators voting (kNN)")


class CategoryScore(BaseModel):
    category: str
    score: float = Field(description="Cosine to the category centroid, or the kNN vote share")


class NeighbourCreator(BaseModel):
    creator_id: UUID
    display_name: str
    categories: list[str]
    similarity: float


class CategoryProbeResponse(BaseModel):
    embedded_text: str = Field(description="The text after cleaning: what the model read")
    index_size: int = Field(description="Creators with a current vector")
    by_centroid: list[CategoryScore]
    by_vote: list[CategoryScore]
    neighbours: list[NeighbourCreator]
