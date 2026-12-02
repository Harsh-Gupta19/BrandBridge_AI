"""B15a: the campaigns a creator can ask about, for the Knowledge home and the Ask buttons.

* Askable = exactly ``LINKED_CAMPAIGNS`` (proposals, collaborations, match PASS), the rule
  POST /knowledge/ask applies, so the list and the ask path never disagree.
* "Review" campaigns (match REVIEW_REQUIRED only) are listed with ``link = review`` and
  ``askable = False`` until the knowledge owner agrees to open them (decision D2).
* "Open" campaigns: a published, discoverable campaign the creator is not linked to may still be
  asked about, for its shared product sheet only (``link = open``, ``askable = True``): to
  understand the product before applying. Listed when the list is for one brand (the "Their rules"
  card on the brand page) and returned by ``get``. The brand's guidelines, campaign documents and
  AI sample guideline need a link. A Review campaign that is open is open.
* Documents: shared with creators, for the campaign's product or attached to the campaign,
  counted by ``ingest_status`` (ready = READY, reading = PENDING + PROCESSING, failed = FAILED).
  One campaign (B15) also lists them by name, product, pages, sections and status. With
  RAG_SAMPLE_GUIDELINES_ENABLED the campaign's brand's AI sample guideline is one of them
  (``source_kind`` AI_SAMPLE_GUIDELINE), exactly the sample a question about it may cite.

Read only. Creator role only (the active role); RAG off → 404 (the knowledge router).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.rag import samples
from app.core.config import settings
from app.models.user import User
from app.repositories.creator_repo import CreatorRepository
from app.repositories.knowledge_campaigns_repo import (
    CampaignLinkRow,
    KnowledgeCampaignsRepository,
    SharedDocumentRow,
)
from app.schemas.knowledge_campaigns import (
    CampaignDocumentCounts,
    CampaignDocumentOut,
    CampaignLink,
    DocumentReading,
    KnowledgeCampaignOut,
    KnowledgeCampaignsPage,
)

# B15a groups: Applied · Invited you · In collaboration · Matched / Review.
_ORDER: dict[str, int] = {"proposal": 0, "invitation": 1, "collaboration": 2, "match": 3, "open": 4,
                         "review": 5}


class KnowledgeCampaignNotFound(Exception):
    """Not a campaign this creator is linked to (404)."""


def link_of(row: CampaignLinkRow, askable: bool, open_only: bool = False) -> CampaignLink:
    if open_only:
        return "open"
    if not askable:
        return "review"
    if row.has_collaboration:
        return "collaboration"
    if row.has_own_proposal:
        return "proposal"
    if row.has_invitation:
        return "invitation"
    return "match"


def reading_of(ingest_status: str) -> DocumentReading:
    if ingest_status == "READY":
        return "ready"
    if ingest_status == "FAILED":
        return "failed"
    return "reading"


def document_out(row: SharedDocumentRow) -> CampaignDocumentOut:
    return CampaignDocumentOut(
        id=row.id, title=row.title, filename=row.filename, document_type=row.document_type,
        product_name=row.product_name, page_count=row.page_count,
        sections=row.sections if row.ingest_status == "READY" else 0,
        status=reading_of(row.ingest_status),
        source_kind=samples.SOURCE_SAMPLE if row.is_sample else samples.SOURCE_DOCUMENT,
    )


class KnowledgeCampaignsService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = KnowledgeCampaignsRepository(db)
        self.creators = CreatorRepository(db)

    def _creator_id(self, user: User) -> UUID | None:
        profile = self.creators.get_by_user(user.id)
        return profile.id if profile is not None else None

    def _items(self, creator_id: UUID, ids: set[UUID], askable: set[UUID],
               open_only: frozenset[UUID] | set[UUID] = frozenset()) -> list[KnowledgeCampaignOut]:
        samples_on = settings.rag_sample_guidelines_enabled
        counts = self.repo.shared_document_counts(
            list(ids - open_only), samples=samples_on)
        if open_only:  # not linked: the product sheet only
            counts |= self.repo.shared_document_counts(list(open_only), samples=samples_on,
                                                       linked=False)
        out = []
        for row in self.repo.campaign_links(creator_id, list(ids)):
            by_status = counts.get(row.campaign_id, {})
            is_open = row.campaign_id in open_only
            is_askable = row.campaign_id in askable or is_open
            out.append(KnowledgeCampaignOut(
                campaign_id=row.campaign_id,
                campaign_name=row.campaign_name,
                brand_id=row.brand_id,
                brand_name=row.brand_name,
                link=link_of(row, is_askable, is_open),
                askable=is_askable,
                match_pct=round(row.match_score * 100) if row.match_score is not None else None,
                documents=CampaignDocumentCounts(
                    ready=by_status.get("READY", 0),
                    reading=by_status.get("PENDING", 0) + by_status.get("PROCESSING", 0),
                    failed=by_status.get("FAILED", 0),
                ),
            ))
        # By group, then best match first, then name.
        out.sort(key=lambda i: (_ORDER[i.link], -(i.match_pct or -1), i.campaign_name.lower()))
        return out

    def list(self, user: User, *, brand_id: UUID | None = None, limit: int = 50,
             offset: int = 0) -> KnowledgeCampaignsPage:
        creator_id = self._creator_id(user)
        if creator_id is None:
            return KnowledgeCampaignsPage(items=[], total=0)
        askable = self.repo.linked_campaign_ids(creator_id)
        review = self.repo.review_only_campaign_ids(creator_id)
        # For one brand: its published campaigns the creator hasn't applied to are askable too.
        open_only = (self.repo.open_campaign_ids(brand_id) - askable) if brand_id else set()
        items = self._items(creator_id, askable | review | open_only, askable, open_only)
        if brand_id is not None:
            items = [i for i in items if i.brand_id == brand_id]
        return KnowledgeCampaignsPage(items=items[offset: offset + limit], total=len(items))

    def get(self, user: User, campaign_id: UUID) -> KnowledgeCampaignOut:
        """One campaign the creator is linked to (Review included, not askable) or that is open to
        everyone for its product sheet; else 404."""
        creator_id = self._creator_id(user)
        if creator_id is None:
            raise KnowledgeCampaignNotFound(str(campaign_id))
        askable = self.repo.linked_campaign_ids(creator_id)
        review = self.repo.review_only_campaign_ids(creator_id)
        open_only = (
            {campaign_id} if campaign_id not in askable and self.repo.is_open_campaign(campaign_id)
            else set())
        if campaign_id not in askable and campaign_id not in review and not open_only:
            raise KnowledgeCampaignNotFound(str(campaign_id))
        [item] = self._items(creator_id, {campaign_id}, askable, open_only)
        # B15's "What's searchable here" names each document (the list keeps counts only).
        item.shared_documents = [document_out(r) for r in self.repo.shared_documents(
            campaign_id, samples=settings.rag_sample_guidelines_enabled,
            linked=not open_only)]
        return item
