"""Repository for eligibility_exclusions, match_scores, match_evidence and model_versions.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.models.collaboration import Collaboration
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import CollaborationStatus
from app.models.match_evidence import MatchEvidence
from app.models.match_score import MatchScore
from app.models.model_version import ModelVersion
from app.models.proposal import Proposal


class MatchRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- eligibility_exclusions ----------------------------------------------

    def replace_exclusions(self, campaign_id: UUID, rows: Sequence[EligibilityExclusion]) -> None:
        """A re-run replaces the campaign's decisions: delete every row, insert the new set."""
        self._db.execute(
            delete(EligibilityExclusion).where(EligibilityExclusion.campaign_id == campaign_id)
        )
        if rows:
            self._db.add_all(rows)
        self._db.flush()

    def list_exclusions(self, campaign_id: UUID) -> list[EligibilityExclusion]:
        stmt = (
            select(EligibilityExclusion)
            .where(EligibilityExclusion.campaign_id == campaign_id)
            .order_by(EligibilityExclusion.rule_code, EligibilityExclusion.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def exclusion_counts(self, campaign_id: UUID) -> dict[str, int]:
        """Rows per rule_code, the numbers the "who was filtered out" screen shows."""
        stmt = (
            select(EligibilityExclusion.rule_code, func.count())
            .where(EligibilityExclusion.campaign_id == campaign_id)
            .group_by(EligibilityExclusion.rule_code)
        )
        return {code: int(count) for code, count in self._db.execute(stmt)}

    # ---- match_scores / match_evidence -------------------------------------------

    def replace_scores(
        self, campaign_id: UUID, direction: str, rows: Sequence[MatchScore]
    ) -> list[MatchScore]:
        """A re-run replaces the campaign's rows for that direction (and their evidence)."""
        old_ids = list(
            self._db.execute(
                select(MatchScore.id).where(
                    MatchScore.campaign_id == campaign_id, MatchScore.direction == direction
                )
            ).scalars()
        )
        linked = self._detach_proposals(old_ids)
        if old_ids:
            self._db.execute(delete(MatchEvidence).where(MatchEvidence.match_score_id.in_(old_ids)))
            self._db.execute(delete(MatchScore).where(MatchScore.id.in_(old_ids)))
        if rows:
            self._db.add_all(rows)
        self._db.flush()
        self._relink_proposals(linked, rows)
        return list(rows)

    def replace_creator_scores(
        self, creator_id: UUID, direction: str, rows: Sequence[MatchScore]
    ) -> list[MatchScore]:
        """Direction B: a refresh replaces the creator's rows for that direction."""
        old_ids = list(
            self._db.execute(
                select(MatchScore.id).where(
                    MatchScore.creator_id == creator_id, MatchScore.direction == direction
                )
            ).scalars()
        )
        linked = self._detach_proposals(old_ids)
        if old_ids:
            self._db.execute(delete(MatchEvidence).where(MatchEvidence.match_score_id.in_(old_ids)))
            self._db.execute(delete(MatchScore).where(MatchScore.id.in_(old_ids)))
        if rows:
            self._db.add_all(rows)
        self._db.flush()
        self._relink_proposals(linked, rows)
        return list(rows)

    def _detach_proposals(self, score_ids: Sequence[UUID]) -> dict[UUID, tuple[UUID, UUID]]:
        """Proposals remember the score they came from (``proposals.match_score_id``). Before a
        re-run deletes those scores, unhook the proposals and return, per proposal, the
        (campaign, creator) pair its score was for, so the new score of that pair can be linked."""
        if not score_ids:
            return {}
        pairs = {
            score_id: (campaign_id, creator_id)
            for score_id, campaign_id, creator_id in self._db.execute(
                select(MatchScore.id, MatchScore.campaign_id, MatchScore.creator_id).where(
                    MatchScore.id.in_(score_ids)
                )
            )
        }
        linked = {
            proposal_id: pairs[score_id]
            for proposal_id, score_id in self._db.execute(
                select(Proposal.id, Proposal.match_score_id).where(
                    Proposal.match_score_id.in_(score_ids)
                )
            )
        }
        if linked:
            self._db.execute(
                update(Proposal).where(Proposal.id.in_(linked)).values(match_score_id=None)
            )
        return linked

    def _relink_proposals(
        self, linked: dict[UUID, tuple[UUID, UUID]], rows: Sequence[MatchScore]
    ) -> None:
        """Point each unhooked proposal at the new score of the same pair; a pair the re-run no
        longer scores leaves the proposal without one."""
        if not linked:
            return
        new_ids = {(r.campaign_id, r.creator_id): r.id for r in rows}
        for proposal_id, pair in linked.items():
            if pair in new_ids:
                self._db.execute(
                    update(Proposal)
                    .where(Proposal.id == proposal_id)
                    .values(match_score_id=new_ids[pair])
                )

    def list_creator_scores(
        self, creator_id: UUID, direction: str, limit: int | None = None
    ) -> list[MatchScore]:
        stmt = (
            select(MatchScore)
            .where(MatchScore.creator_id == creator_id, MatchScore.direction == direction)
            .order_by(MatchScore.final_rank.asc().nulls_last(), MatchScore.reciprocal_score.desc())
        )
        if limit:
            stmt = stmt.limit(limit)
        return list(self._db.execute(stmt).scalars())

    def get_score(self, score_id: UUID) -> MatchScore | None:
        return self._db.get(MatchScore, score_id)

    def pair_scores(self, campaign_id: UUID, creator_id: UUID) -> list[MatchScore]:
        stmt = select(MatchScore).where(
            MatchScore.campaign_id == campaign_id, MatchScore.creator_id == creator_id
        )
        return list(self._db.execute(stmt).scalars())

    def add_evidence(self, rows: Sequence[MatchEvidence]) -> None:
        if rows:
            self._db.add_all(rows)
            self._db.flush()

    def list_scores(
        self, campaign_id: UUID, direction: str, limit: int | None = None
    ) -> list[MatchScore]:
        stmt = (
            select(MatchScore)
            .where(MatchScore.campaign_id == campaign_id, MatchScore.direction == direction)
            .order_by(MatchScore.final_rank.asc().nulls_last(), MatchScore.reciprocal_score.desc())
        )
        if limit:
            stmt = stmt.limit(limit)
        return list(self._db.execute(stmt).scalars())

    def evidence_for(self, score_ids: Sequence[UUID]) -> dict[UUID, list[MatchEvidence]]:
        if not score_ids:
            return {}
        stmt = (
            select(MatchEvidence)
            .where(MatchEvidence.match_score_id.in_(list(score_ids)))
            .order_by(MatchEvidence.kind, MatchEvidence.label)
        )
        out: dict[UUID, list[MatchEvidence]] = {}
        for row in self._db.execute(stmt).scalars():
            out.setdefault(row.match_score_id, []).append(row)
        return out

    def score_counts(self, campaign_id: UUID, direction: str) -> dict[str, int]:
        stmt = (
            select(MatchScore.eligibility_status, func.count())
            .where(MatchScore.campaign_id == campaign_id, MatchScore.direction == direction)
            .group_by(MatchScore.eligibility_status)
        )
        return {str(getattr(k, "value", k)): int(n) for k, n in self._db.execute(stmt)}

    # ---- collaborations (workload and history) ---------------------------------------

    def collaboration_counts(self, creator_ids: Sequence[UUID]) -> dict[UUID, tuple[int, int]]:
        """creator_id -> (active collaborations, all collaborations)."""
        if not creator_ids:
            return {}
        live = (
            CollaborationStatus.ACTIVE,
            CollaborationStatus.IN_PRODUCTION,
            CollaborationStatus.IN_REVIEW,
        )
        stmt = (
            select(
                Collaboration.creator_id,
                func.count(),
                func.count().filter(Collaboration.status.in_(live)),
            )
            .where(Collaboration.creator_id.in_(list(creator_ids)))
            .group_by(Collaboration.creator_id)
        )
        return {cid: (int(active), int(total)) for cid, total, active in self._db.execute(stmt)}

    # ---- model_versions --------------------------------------------------------------

    def active_model(self) -> ModelVersion | None:
        stmt = select(ModelVersion).where(ModelVersion.is_active.is_(True)).limit(1)
        return self._db.execute(stmt).scalar_one_or_none()
