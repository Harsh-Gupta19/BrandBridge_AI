"""SQL for B15a: the campaigns a creator may ask about, how each is linked, and its documents.

The linkage is ``chunk_search_repo.LINKED_CAMPAIGNS`` itself (imported, never copied), so a
campaign listed here as askable is exactly a campaign POST /knowledge/ask accepts for the same
creator. Campaigns the creator is only "Review" for (match_scores REVIEW_REQUIRED) are read
separately: they are listed but not askable (decision D2).

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.repositories.chunk_search_repo import LINKED_CAMPAIGNS


@dataclass(frozen=True)
class CampaignLinkRow:
    campaign_id: UUID
    campaign_name: str
    brand_id: UUID
    brand_name: str
    has_collaboration: bool
    has_own_proposal: bool
    has_invitation: bool
    has_pass: bool
    has_review: bool
    match_score: float | None


_DETAILS = text("""
    SELECT c.id, c.title, b.id, b.brand_name,
           EXISTS (SELECT 1 FROM collaborations co
                    WHERE co.campaign_id = c.id AND co.creator_id = :creator_id
                      AND co.status <> 'CANCELLED'),
           EXISTS (SELECT 1 FROM proposals p
                    WHERE p.campaign_id = c.id AND p.creator_profile_id = :creator_id
                      AND p.status NOT IN ('WITHDRAWN', 'REJECTED') AND p.initiated_by <> 'BRAND'),
           EXISTS (SELECT 1 FROM proposals p
                    WHERE p.campaign_id = c.id AND p.creator_profile_id = :creator_id
                      AND p.status NOT IN ('WITHDRAWN', 'REJECTED', 'DRAFT')
                      AND p.initiated_by = 'BRAND'),
           EXISTS (SELECT 1 FROM match_scores m
                    WHERE m.campaign_id = c.id AND m.creator_id = :creator_id
                      AND m.eligibility_status = 'PASS'),
           EXISTS (SELECT 1 FROM match_scores m
                    WHERE m.campaign_id = c.id AND m.creator_id = :creator_id
                      AND m.eligibility_status = 'REVIEW_REQUIRED'),
           (SELECT max(m.reciprocal_score) FROM match_scores m
             WHERE m.campaign_id = c.id AND m.creator_id = :creator_id)
      FROM campaigns c
      JOIN brand_profiles b ON b.id = c.brand_profile_id
     WHERE c.id IN :ids
""").bindparams(bindparam("ids", expanding=True))

# Documents a linked creator can search for a campaign: shared with creators, for the
# campaign's product or attached to the campaign (the CreatorScope rule of chunk_search_repo).
_DOCUMENTS = text("""
    SELECT c.id, d.ingest_status, count(DISTINCT d.id)
      FROM campaigns c
      JOIN documents d
        ON d.visibility = 'SHARED_WITH_CREATORS'
       AND ((c.product_id IS NOT NULL AND d.product_id = c.product_id) OR d.campaign_id = c.id)
     WHERE c.id IN :ids
     GROUP BY c.id, d.ingest_status
""").bindparams(bindparam("ids", expanding=True))

_REVIEW_ONLY = text(f"""
    SELECT DISTINCT m.campaign_id FROM match_scores m
     WHERE m.creator_id = :creator_id AND m.eligibility_status = 'REVIEW_REQUIRED'
       AND m.campaign_id NOT IN ({LINKED_CAMPAIGNS})
""")


class KnowledgeCampaignsRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def linked_campaign_ids(self, creator_id: UUID) -> set[UUID]:
        """Exactly the campaigns POST /knowledge/ask accepts for this creator."""
        return {r[0] for r in self._db.execute(text(LINKED_CAMPAIGNS), {"creator_id": creator_id})}

    def review_only_campaign_ids(self, creator_id: UUID) -> set[UUID]:
        """Campaigns the creator is "Review" for and not otherwise linked to (not askable)."""
        return {r[0] for r in self._db.execute(_REVIEW_ONLY, {"creator_id": creator_id})}

    def campaign_links(self, creator_id: UUID, ids: Sequence[UUID]) -> list[CampaignLinkRow]:
        if not ids:
            return []
        rows = self._db.execute(_DETAILS, {"creator_id": creator_id, "ids": list(ids)})
        return [
            CampaignLinkRow(
                campaign_id=r[0], campaign_name=r[1], brand_id=r[2], brand_name=r[3],
                has_collaboration=bool(r[4]), has_own_proposal=bool(r[5]),
                has_invitation=bool(r[6]), has_pass=bool(r[7]), has_review=bool(r[8]),
                match_score=float(r[9]) if r[9] is not None else None,
            )
            for r in rows
        ]

    def shared_document_counts(self, ids: Sequence[UUID]) -> dict[UUID, dict[str, int]]:
        """campaign -> {ingest_status: count} of the documents shared with linked creators."""
        out: dict[UUID, dict[str, int]] = {}
        if not ids:
            return out
        for campaign_id, ingest_status, count in self._db.execute(_DOCUMENTS, {"ids": list(ids)}):
            out.setdefault(campaign_id, {})[ingest_status] = int(count)
        return out
