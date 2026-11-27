"""SQL for loading label files into pair_labels (scripts/pair_labels_file.py). Never commits."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.creator_profile import CreatorProfile
from app.models.pair_label import PairLabel


def _uuids(ids: Iterable[str]) -> list[UUID]:
    out = set()
    for x in ids:
        try:
            out.add(UUID(str(x)))
        except ValueError:
            continue  # not a uuid: reported as unknown by the plan
    return sorted(out)


class PairLabelFileRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def campaign_splits(self, campaign_ids: Iterable[str]) -> dict[str, str | None]:
        rows = self.db.execute(
            select(Campaign.id, BrandProfile.ml_split)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .where(Campaign.id.in_(_uuids(campaign_ids)))
        )
        return {str(c): s for c, s in rows}

    def existing_creators(self, creator_ids: Iterable[str]) -> set[str]:
        return {str(c) for c in self.db.scalars(
            select(CreatorProfile.id).where(CreatorProfile.id.in_(_uuids(creator_ids)))
        )}

    def present(self, ids: Sequence[UUID]) -> int:
        if not ids:
            return 0
        n = 0
        for start in range(0, len(ids), 1000):
            n += int(self.db.scalar(
                select(func.count()).select_from(PairLabel)
                .where(PairLabel.id.in_(list(ids[start : start + 1000])))
            ) or 0)
        return n

    def insert(self, rows: Sequence[Mapping[str, Any]]) -> int:
        """ON CONFLICT DO NOTHING (id or campaign + creator + rater + rubric): re-runs add 0."""
        written = 0
        for start in range(0, len(rows), 500):
            stmt = (
                pg_insert(PairLabel)
                .values(list(rows[start : start + 500]))
                .on_conflict_do_nothing()
                .returning(PairLabel.id)
            )
            written += len(self.db.execute(stmt).all())
        return written

    def count_set(self, label_source: str) -> int:
        return int(self.db.scalar(
            select(func.count()).select_from(PairLabel).where(PairLabel.label_source == label_source)
        ) or 0)

    def delete_set(self, label_source: str) -> int:
        return self.db.execute(
            delete(PairLabel).where(PairLabel.label_source == label_source)
        ).rowcount or 0

    def counts(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        split = func.coalesce(PairLabel.ml_split, "(not marked)")
        q = select(PairLabel.label_source, split, func.count()).group_by(PairLabel.label_source, split)
        for source, s, n in self.db.execute(q):
            out.setdefault(source, {})[s] = n
        return {k: dict(sorted(v.items())) for k, v in sorted(out.items())}
