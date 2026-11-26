"""Search representation upkeep: rows by encoder revision, and removing superseded ones.
Never commits."""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.creator_representation import CreatorRepresentation
from app.models.search_representation import BrandRepresentation, CampaignRepresentation

TABLES = {"creator": CreatorRepresentation, "brand": BrandRepresentation,
          "campaign": CampaignRepresentation}


class SearchMaintenanceRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def counts(self) -> dict[str, dict[str, dict[str, int]]]:
        """kind -> current / old -> encoder revision -> rows."""
        out: dict[str, dict[str, dict[str, int]]] = {}
        for kind, model in TABLES.items():
            rows = self._db.execute(
                select(model.is_current, model.encoder_revision, func.count())
                .group_by(model.is_current, model.encoder_revision)).all()
            entry: dict[str, dict[str, int]] = {"current": {}, "old": {}}
            for is_current, revision, n in rows:
                entry["current" if is_current else "old"][revision] = n
            out[kind] = entry
        return out

    def delete_old(self, keep_revision: str) -> dict[str, int]:
        """Delete rows that are not current and not of ``keep_revision``."""
        out = {}
        for kind, model in TABLES.items():
            result = self._db.execute(delete(model).where(
                model.is_current.is_(False), model.encoder_revision != keep_revision))
            out[kind] = int(result.rowcount or 0)
        return out
