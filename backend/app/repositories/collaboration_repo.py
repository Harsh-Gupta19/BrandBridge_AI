"""Repository for collaborations and agreements.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agreement import Agreement
from app.models.collaboration import Collaboration
from app.models.collaboration_outcome import CollaborationOutcome


class CollaborationRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get(self, collaboration_id: UUID) -> Collaboration | None:
        return self._db.get(Collaboration, collaboration_id)

    def add(self, row: Collaboration) -> Collaboration:
        self._db.add(row)
        self._db.flush()
        return row

    def for_proposal(self, proposal_id: UUID) -> Collaboration | None:
        stmt = select(Collaboration).where(Collaboration.accepted_proposal_id == proposal_id)
        return self._db.execute(stmt).scalar_one_or_none()

    def for_proposals(self, proposal_ids: list[UUID]) -> dict[UUID, UUID]:
        """accepted_proposal_id -> collaboration id, for the proposals that were accepted."""
        if not proposal_ids:
            return {}
        stmt = select(Collaboration.accepted_proposal_id, Collaboration.id).where(
            Collaboration.accepted_proposal_id.in_(proposal_ids)
        )
        return {p: c for p, c in self._db.execute(stmt)}

    def list_for_brand(self, brand_id: UUID) -> list[Collaboration]:
        stmt = (
            select(Collaboration)
            .where(Collaboration.brand_id == brand_id)
            .order_by(Collaboration.created_at.desc(), Collaboration.id)
        )
        return list(self._db.execute(stmt).scalars())

    def list_for_campaign(self, campaign_id: UUID) -> list[Collaboration]:
        stmt = (
            select(Collaboration)
            .where(Collaboration.campaign_id == campaign_id)
            .order_by(Collaboration.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def list_for_creator(self, creator_id: UUID) -> list[Collaboration]:
        stmt = (
            select(Collaboration)
            .where(Collaboration.creator_id == creator_id)
            .order_by(Collaboration.created_at.desc(), Collaboration.id)
        )
        return list(self._db.execute(stmt).scalars())

    # ---- agreements ----------------------------------------------------------------------

    def latest_agreement(self, collaboration_id: UUID) -> Agreement | None:
        stmt = (
            select(Agreement)
            .where(Agreement.collaboration_id == collaboration_id)
            .order_by(Agreement.version.desc())
            .limit(1)
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def add_agreement(self, row: Agreement) -> Agreement:
        self._db.add(row)
        self._db.flush()
        return row

    # ---- collaboration_outcomes ---------------------------------------------------------

    def outcome_for(self, proposal_id: UUID) -> CollaborationOutcome | None:
        stmt = select(CollaborationOutcome).where(CollaborationOutcome.proposal_id == proposal_id)
        return self._db.execute(stmt).scalar_one_or_none()

    def add_outcome(self, row: CollaborationOutcome) -> CollaborationOutcome:
        self._db.add(row)
        self._db.flush()
        return row
