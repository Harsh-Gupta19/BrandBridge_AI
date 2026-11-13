"""Repository for eligibility_exclusions (and, later, match_scores, match_evidence,
model_versions).

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.eligibility_exclusion import EligibilityExclusion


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
