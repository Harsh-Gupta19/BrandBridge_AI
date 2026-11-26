"""Repository for proposals and proposal_versions.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import InitiatedBy, ProposalStatus
from app.models.proposal import Proposal
from app.models.proposal_version import ProposalVersion

# A proposal still being negotiated: a new one for the same pair is refused.
OPEN_STATUSES = (
    ProposalStatus.SUBMITTED,
    ProposalStatus.REVIEWING,
    ProposalStatus.COUNTER_OFFER,
)


class ProposalRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get(self, proposal_id: UUID) -> Proposal | None:
        return self._db.get(Proposal, proposal_id)

    def add(self, row: Proposal) -> Proposal:
        self._db.add(row)
        self._db.flush()
        return row

    def open_for_pairs(self, campaign_id: UUID, creator_ids: Sequence[UUID]) -> set[UUID]:
        """The creators who already have an open proposal on this campaign."""
        if not creator_ids:
            return set()
        stmt = select(Proposal.creator_profile_id).where(
            Proposal.campaign_id == campaign_id,
            Proposal.creator_profile_id.in_(list(creator_ids)),
            Proposal.status.in_(OPEN_STATUSES),
        )
        return set(self._db.execute(stmt).scalars())

    def drafts_for_pairs(
        self, campaign_id: UUID, creator_ids: Sequence[UUID], initiated_by: InitiatedBy
    ) -> dict[UUID, Proposal]:
        """One side's saved, unsent drafts on this campaign, by creator (newest wins)."""
        if not creator_ids:
            return {}
        stmt = (
            select(Proposal)
            .where(
                Proposal.campaign_id == campaign_id,
                Proposal.creator_profile_id.in_(list(creator_ids)),
                Proposal.status == ProposalStatus.DRAFT,
                Proposal.initiated_by == initiated_by,
            )
            .order_by(Proposal.updated_at)
        )
        return {p.creator_profile_id: p for p in self._db.execute(stmt).scalars()}

    def add_version(self, row: ProposalVersion) -> ProposalVersion:
        self._db.add(row)
        self._db.flush()
        return row

    def version(self, proposal_id: UUID, version_no: int) -> ProposalVersion | None:
        stmt = select(ProposalVersion).where(
            ProposalVersion.proposal_id == proposal_id, ProposalVersion.version_no == version_no
        )
        return self._db.execute(stmt).scalar_one_or_none()
