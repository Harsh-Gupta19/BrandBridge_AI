"""SQL for Task D (app/services/campaign_date_redistribution.py). Never commits.

Seeded is decided as in app/repositories/ai_routing_repo.py: the campaign id, its brand id and
the brand owner's user id are version-5 UUIDs (the seed import) and the brand has no document
the seed did not load. Checked in Python (UUID.version), so it runs on any database.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date
from uuid import UUID

from sqlalchemy import exists, or_, select, update
from sqlalchemy.orm import Session

from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.collaboration import Collaboration
from app.models.document import Document
from app.models.enums import CampaignStatus
from app.models.proposal import Proposal
from app.repositories.ai_routing_repo import SEED_DOCUMENT_TYPES, seeded_id
from app.services.campaign_date_redistribution import CampaignDates


class CampaignDatesRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def seeded_published(self, *, lock: bool = False) -> list[CampaignDates]:
        """Every seeded PUBLISHED campaign with its dates, brief texts and whether a proposal or
        collaboration hangs off it. ``lock`` takes the campaign rows FOR UPDATE (Postgres)."""
        activity = or_(
            exists().where(Proposal.campaign_id == Campaign.id),
            exists().where(Collaboration.campaign_id == Campaign.id))
        stmt = (
            select(Campaign.id, Campaign.starts_on, Campaign.ends_on, Campaign.brief,
                   Campaign.raw_brief, BrandProfile.id, BrandProfile.user_id,
                   activity.label("activity"))
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .where(Campaign.status == CampaignStatus.PUBLISHED)
            .order_by(Campaign.id)
        )
        if lock:
            stmt = stmt.with_for_update(of=Campaign)
        rows = [r for r in self._db.execute(stmt).all()
                if seeded_id(r[0]) and seeded_id(r[5]) and seeded_id(r[6])]
        uploaded = self._brands_with_uploads({r[5] for r in rows})
        return [CampaignDates(id=r[0], starts_on=r[1], ends_on=r[2], brief=r[3], raw_brief=r[4],
                              has_activity=bool(r[7]))
                for r in rows if r[5] not in uploaded]

    def _brands_with_uploads(self, brand_ids: set[UUID]) -> set[UUID]:
        if not brand_ids:
            return set()
        rows = self._db.execute(
            select(Document.brand_profile_id, Document.owner_id).where(
                or_(Document.brand_profile_id.in_(brand_ids), Document.owner_id.in_(brand_ids)),
                Document.document_type.not_in(SEED_DOCUMENT_TYPES))).all()
        return {i for row in rows for i in row if i in brand_ids}

    def published_windows(self) -> list[tuple[UUID, date, date]]:
        """(id, starts_on, ends_on) of every published, visible, confirmed campaign with both
        dates (seeded and app-created): for the 'running per week' report."""
        from app.models.campaign_requirement import CampaignRequirement

        rows = self._db.execute(
            select(Campaign.id, Campaign.starts_on, Campaign.ends_on)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .join(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
            .where(Campaign.status == CampaignStatus.PUBLISHED,
                   Campaign.is_discoverable.is_(True), BrandProfile.is_discoverable.is_(True),
                   CampaignRequirement.confirmed_at.is_not(None),
                   Campaign.starts_on.is_not(None), Campaign.ends_on.is_not(None))).all()
        return [(r[0], r[1], r[2]) for r in rows]

    def current(self, ids: Sequence[UUID], *, lock: bool = False
                ) -> dict[UUID, tuple[date | None, date | None, str | None, str | None]]:
        stmt = select(Campaign.id, Campaign.starts_on, Campaign.ends_on, Campaign.brief,
                      Campaign.raw_brief).where(Campaign.id.in_(list(ids)))
        if lock:
            stmt = stmt.with_for_update()
        return {r[0]: (r[1], r[2], r[3], r[4]) for r in self._db.execute(stmt).all()}

    def write(self, values: Iterable[tuple[UUID, date, date, str | None, str | None]]) -> int:
        """Set dates and brief texts; returns the number of rows updated (updated_at follows
        the model's onupdate)."""
        updated = 0
        for campaign_id, starts_on, ends_on, brief, raw_brief in values:
            result = self._db.execute(
                update(Campaign).where(Campaign.id == campaign_id).values(
                    starts_on=starts_on, ends_on=ends_on, brief=brief, raw_brief=raw_brief))
            updated += result.rowcount or 0
        return updated
