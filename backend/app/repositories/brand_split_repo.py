"""SQL for the brand train / validation / test split (brand_profiles.ml_split, 0018).

Reads brand and campaign ownership, writes the split restored from the data freeze, and counts
pair labels per split. Portable SQL. Repositories never commit.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.creator_profile import CreatorProfile
from app.models.pair_label import PairLabel
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot


class BrandSplitRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def brand_ids(self) -> list[str]:
        return [str(b) for b in self.db.scalars(select(BrandProfile.id).order_by(BrandProfile.id))]

    def campaign_brands(self) -> dict[str, str]:
        return {
            str(c): str(b)
            for c, b in self.db.execute(select(Campaign.id, Campaign.brand_profile_id))
        }

    def assigned(self) -> dict[str, str]:
        return {
            str(bid): split
            for bid, split in self.db.execute(
                select(BrandProfile.id, BrandProfile.ml_split).where(
                    BrandProfile.ml_split.is_not(None)
                )
            )
        }

    def labels_by_split(self) -> dict[str, dict[str, int]]:
        """pair_labels rows per label_source and the split of the campaign's brand."""
        out: dict[str, dict[str, int]] = {}
        rows = self.db.execute(
            select(PairLabel.label_source, BrandProfile.ml_split, func.count())
            .join(Campaign, Campaign.id == PairLabel.campaign_id)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .group_by(PairLabel.label_source, BrandProfile.ml_split)
        )
        for source, split, n in rows:
            out.setdefault(str(source), {})[split or "none"] = int(n)
        return out

    def write(self, assignment: Mapping[str, str], at: datetime) -> int:
        """Set the split on brands that have none yet; returns the number of rows written."""
        written = 0
        for split in ("train", "validation", "test"):
            ids = [UUID(bid) for bid, s in assignment.items() if s == split]
            for start in range(0, len(ids), 500):
                result = self.db.execute(
                    update(BrandProfile)
                    .where(
                        BrandProfile.id.in_(ids[start : start + 500]),
                        BrandProfile.ml_split.is_(None),
                    )
                    .values(
                        ml_split=split, ml_split_assigned_at=at, updated_at=BrandProfile.updated_at
                    )  # not a profile edit
                    .execution_options(synchronize_session=False)
                )
                written += result.rowcount or 0
        return written

    def creator_splits(self) -> dict[str, str | None]:
        """creator_id -> creator_profiles.ml_split (0016), for every creator."""
        return {
            str(c): s
            for c, s in self.db.execute(select(CreatorProfile.id, CreatorProfile.ml_split))
        }

    def creator_reach(self) -> dict[str, int]:
        """creator_id -> max followers over its accounts, from each account's latest snapshot."""
        last = (
            select(
                SocialMetricSnapshot.social_account_id.label("acc"),
                func.max(SocialMetricSnapshot.captured_at).label("at"),
            )
            .group_by(SocialMetricSnapshot.social_account_id)
            .subquery()
        )
        rows = self.db.execute(
            select(SocialAccount.profile_id, func.max(SocialMetricSnapshot.followers))
            .join(SocialMetricSnapshot, SocialMetricSnapshot.social_account_id == SocialAccount.id)
            .join(
                last,
                (last.c.acc == SocialMetricSnapshot.social_account_id)
                & (last.c.at == SocialMetricSnapshot.captured_at),
            )
            .where(SocialAccount.profile_kind == "CREATOR")
            .group_by(SocialAccount.profile_id)
        )
        return {str(p): int(f or 0) for p, f in rows}

    def write_creator_splits(
        self, changes: Mapping[str, tuple[str | None, str | None]], at: datetime
    ) -> int:
        """Set each creator's split to `after` where it still equals `before`."""
        written = 0
        for cid, (before, after) in changes.items():
            cond = (
                CreatorProfile.ml_split.is_(None)
                if before is None
                else CreatorProfile.ml_split == before
            )
            written += (
                self.db.execute(
                    update(CreatorProfile)
                    .where(CreatorProfile.id == UUID(cid), cond)
                    .values(
                        ml_split=after,
                        ml_split_assigned_at=at if after else None,
                        updated_at=CreatorProfile.updated_at,
                    )
                    .execution_options(synchronize_session=False)
                ).rowcount
                or 0
            )
        return written

    def creator_split_counts(self) -> dict[str, int]:
        return {
            (s or "none"): int(n)
            for s, n in self.db.execute(
                select(CreatorProfile.ml_split, func.count()).group_by(CreatorProfile.ml_split)
            )
        }

    def clear(self) -> int:
        result = self.db.execute(
            update(BrandProfile)
            .where(BrandProfile.ml_split.is_not(None))
            .values(ml_split=None, ml_split_assigned_at=None, updated_at=BrandProfile.updated_at)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount or 0
