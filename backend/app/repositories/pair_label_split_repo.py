"""SQL for pair_labels.ml_split (0018). Portable SQL. Repositories never commit."""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ml.labels.label_splits import LabelRow
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.pair_label import PairLabel


class PairLabelSplitRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def rows(self) -> list[LabelRow]:
        q = (
            select(PairLabel.id, PairLabel.label_source, PairLabel.ml_split, BrandProfile.ml_split)
            .join(Campaign, Campaign.id == PairLabel.campaign_id)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .order_by(PairLabel.id)
        )
        return [LabelRow(str(i), src, cur, brand) for i, src, cur, brand in self.db.execute(q)]

    def mark(self, split: str, label_ids: list[str]) -> int:
        if not label_ids:
            return 0
        result = self.db.execute(
            update(PairLabel)
            .where(PairLabel.id.in_(label_ids), PairLabel.ml_split.is_(None))
            .values(ml_split=split)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount or 0

    def counts(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        split = func.coalesce(PairLabel.ml_split, "(not marked)")
        q = select(PairLabel.label_source, split, func.count()).group_by(
            PairLabel.label_source, split
        )
        for source, split, n in self.db.execute(q):
            out.setdefault(source, {})[split] = n
        return {k: dict(sorted(v.items())) for k, v in sorted(out.items())}

    def reset(self) -> int:
        result = self.db.execute(
            update(PairLabel)
            .where(PairLabel.ml_split.is_not(None))
            .values(ml_split=None)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount or 0
