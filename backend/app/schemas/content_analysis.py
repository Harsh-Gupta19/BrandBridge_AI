"""API contracts for private creator summaries. No ORM dependencies."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class CreatorContentAnalysisOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    creator_id: UUID
    status: str
    snapshot_id: UUID | None = None
    computed_at: datetime | None = None
    stale: bool | None = None
    policy_version: str | None = None
    model_versions: dict[str, str] | None = None
    summary: dict | None = None
    # Typed evidence (taxonomy ids / ISO codes); AI-derived, never a self-declared value.
    posts_analysed: int | None = None
    evidence_category_ids: list[str] | None = None
    evidence_iso_codes: list[str] | None = None
    sponsored_share: float | None = None
    sufficient_support: bool | None = None
