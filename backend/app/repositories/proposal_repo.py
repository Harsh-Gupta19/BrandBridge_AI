"""Repository for proposals, proposal_versions and the messages attached to a proposal.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.campaign import Campaign
from app.models.enums import InitiatedBy, ProposalStatus
from app.models.message import Message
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

    def open_for_pair(self, campaign_id: UUID, creator_id: UUID) -> Proposal | None:
        """The one proposal still being negotiated between this campaign and creator."""
        stmt = select(Proposal).where(
            Proposal.campaign_id == campaign_id,
            Proposal.creator_profile_id == creator_id,
            Proposal.status.in_(OPEN_STATUSES),
        )
        return self._db.execute(stmt).scalars().first()

    def list_for_brand(
        self, brand_id: UUID, *, status: ProposalStatus | None = None
    ) -> list[Proposal]:
        stmt = (
            select(Proposal)
            .join(Campaign, Campaign.id == Proposal.campaign_id)
            .where(Campaign.brand_profile_id == brand_id)
            .order_by(Proposal.updated_at.desc(), Proposal.id)
        )
        if status is not None:
            stmt = stmt.where(Proposal.status == status)
        return list(self._db.execute(stmt).scalars())

    def list_for_creator(
        self, creator_id: UUID, *, status: ProposalStatus | None = None
    ) -> list[Proposal]:
        stmt = (
            select(Proposal)
            .where(Proposal.creator_profile_id == creator_id)
            .order_by(Proposal.updated_at.desc(), Proposal.id)
        )
        if status is not None:
            stmt = stmt.where(Proposal.status == status)
        return list(self._db.execute(stmt).scalars())

    def list_for_campaign(self, campaign_id: UUID) -> list[Proposal]:
        stmt = select(Proposal).where(Proposal.campaign_id == campaign_id)
        return list(self._db.execute(stmt).scalars())

    def status_counts(self, proposals: Sequence[Proposal]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for p in proposals:
            key = str(getattr(p.status, "value", p.status))
            counts[key] = counts.get(key, 0) + 1
        return counts

    # ---- versions ------------------------------------------------------------------------

    def add_version(self, row: ProposalVersion) -> ProposalVersion:
        self._db.add(row)
        self._db.flush()
        return row

    def version(self, proposal_id: UUID, version_no: int) -> ProposalVersion | None:
        stmt = select(ProposalVersion).where(
            ProposalVersion.proposal_id == proposal_id, ProposalVersion.version_no == version_no
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def list_versions(self, proposal_id: UUID) -> list[ProposalVersion]:
        stmt = (
            select(ProposalVersion)
            .where(ProposalVersion.proposal_id == proposal_id)
            .order_by(ProposalVersion.version_no)
        )
        return list(self._db.execute(stmt).scalars())

    def first_version(self, proposal_id: UUID) -> ProposalVersion | None:
        return self.version(proposal_id, 1)

    def current_version(self, proposal: Proposal) -> ProposalVersion | None:
        return self.version(proposal.id, proposal.current_version)

    # ---- messages ------------------------------------------------------------------------

    def add_message(self, row: Message) -> Message:
        self._db.add(row)
        self._db.flush()
        return row

    def list_messages(
        self, *, proposal_id: UUID | None = None, collaboration_id: UUID | None = None
    ) -> list[Message]:
        stmt = select(Message).order_by(Message.created_at, Message.id)
        if proposal_id is not None:
            stmt = stmt.where(Message.proposal_id == proposal_id)
        if collaboration_id is not None:
            stmt = stmt.where(Message.collaboration_id == collaboration_id)
        return list(self._db.execute(stmt).scalars())
