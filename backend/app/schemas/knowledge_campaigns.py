"""B15a: the campaigns a creator can ask about (GET /knowledge/campaigns and /{campaign_id}).

Never imports SQLAlchemy models.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

# How the creator is linked to the campaign. "review" campaigns are listed but not askable
# until the knowledge owner agrees to open them (decision D2).
CampaignLink = Literal["proposal", "invitation", "collaboration", "match", "review"]


class CampaignDocumentCounts(BaseModel):
    """Documents shared with creators for this campaign (its product or attached to it)."""

    ready: int = 0
    # PENDING + PROCESSING.
    reading: int = 0
    failed: int = 0


class KnowledgeCampaignOut(BaseModel):
    campaign_id: UUID
    campaign_name: str
    brand_id: UUID
    brand_name: str
    link: CampaignLink
    # False only for "review": POST /knowledge/ask would refuse the campaign.
    askable: bool
    match_pct: int | None = Field(default=None, ge=0, le=100)
    documents: CampaignDocumentCounts


class KnowledgeCampaignsPage(BaseModel):
    items: list[KnowledgeCampaignOut]
    total: int
