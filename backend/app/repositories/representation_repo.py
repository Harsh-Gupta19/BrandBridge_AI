"""Repository for creator_representations (and, later, creator_content_clusters).

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.creator_representation import CreatorRepresentation


class RepresentationRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get_current(self, creator_id: UUID) -> CreatorRepresentation | None:
        stmt = select(CreatorRepresentation).where(
            CreatorRepresentation.creator_id == creator_id,
            CreatorRepresentation.is_current.is_(True),
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def current_versions(self, creator_ids: Sequence[UUID]) -> dict[UUID, str]:
        """representation_version of each creator's current row, for the ones that have one."""
        if not creator_ids:
            return {}
        stmt = select(
            CreatorRepresentation.creator_id, CreatorRepresentation.representation_version
        ).where(
            CreatorRepresentation.creator_id.in_(creator_ids),
            CreatorRepresentation.is_current.is_(True),
        )
        return {creator_id: version for creator_id, version in self._db.execute(stmt)}

    def add(self, row: CreatorRepresentation) -> CreatorRepresentation:
        self._db.add(row)
        self._db.flush()
        return row

    def make_current(self, row: CreatorRepresentation) -> None:
        """Swap: every other row of the creator becomes history, ``row`` the current one.

        Old rows are never deleted; match_scores.representation_version points at them.
        """
        self._db.execute(
            update(CreatorRepresentation)
            .where(
                CreatorRepresentation.creator_id == row.creator_id,
                CreatorRepresentation.id != row.id,
                CreatorRepresentation.is_current.is_(True),
            )
            .values(is_current=False)
        )
        self._db.flush()
        row.is_current = True
        self._db.flush()

    def count_current(self) -> int:
        stmt = select(func.count()).where(CreatorRepresentation.is_current.is_(True))
        return int(self._db.execute(stmt).scalar_one())
