"""B15a: the campaigns a creator can ask about (GET /knowledge/campaigns and /{campaign_id}).

Never imports SQLAlchemy models.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

# How the creator is linked to the campaign. "review" campaigns are listed but not askable
# until the knowledge owner agrees to open them (decision D2).
CampaignLink = Literal["proposal", "invitation", "collaboration", "match", "review", "open"]


class CampaignDocumentCounts(BaseModel):
    """Documents shared with creators for this campaign (its product or attached to it)."""

    ready: int = 0
    # PENDING + PROCESSING.
    reading: int = 0
    failed: int = 0


# Reading status of one shared document, as the B15 "What's searchable here" card shows it.
DocumentReading = Literal["ready", "reading", "failed"]


class CampaignDocumentOut(BaseModel):
    """One document a linked creator's questions about this campaign search (B15 side card)."""

    id: UUID
    title: str
    filename: str
    document_type: str
    product_name: str | None = None
    page_count: int | None = None
    # Distinct sections read from it (0 while it is still being read).
    sections: int = 0
    status: DocumentReading
    # AI_SAMPLE_GUIDELINE: a sample guideline written by BrandBridge AI, not issued by the brand.
    source_kind: Literal["DOCUMENT", "AI_SAMPLE_GUIDELINE"] = "DOCUMENT"


class KnowledgeCampaignOut(BaseModel):
    campaign_id: UUID
    campaign_name: str
    brand_id: UUID
    brand_name: str
    link: CampaignLink
    # False only for "review": POST /knowledge/ask would refuse the campaign. "open": the creator
    # isn't linked to this published campaign but may ask about its product sheet.
    askable: bool
    match_pct: int | None = Field(default=None, ge=0, le=100)
    documents: CampaignDocumentCounts
    # Only on GET /knowledge/campaigns/{id} (B15); the list leaves it empty.
    shared_documents: list[CampaignDocumentOut] = Field(default_factory=list)


class KnowledgeCampaignsPage(BaseModel):
    items: list[KnowledgeCampaignOut]
    total: int
