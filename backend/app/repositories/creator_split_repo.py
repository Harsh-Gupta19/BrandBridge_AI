"""SQL for the creator train / validation / test split (creator_profiles.ml_split).

Reads the attributes the planner balances on and writes the frozen split. Portable SQL (runs on
PostgreSQL and on the SQLite unit-test database). Repositories never commit.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ml.dataset_split import CreatorFeatures
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot


def followers_bucket(followers: int | None) -> str:
    if followers is None:
        return "unknown"
    if followers < 10_000:
        return "<10k"
    if followers < 100_000:
        return "10k-100k"
    if followers < 1_000_000:
        return "100k-1M"
    return "1M+"


def posts_bucket(posts: int) -> str:
    return "<10" if posts < 10 else "10-29" if posts < 30 else "30-59" if posts < 60 else "60+"


def language_group(languages: Sequence[str] | None) -> str:
    first = (languages or [None])[0]
    return first if first in ("en", "hi") else "other" if first else "none"


def _platform(value: Any) -> str:
    return str(getattr(value, "value", value) or "").upper()


class CreatorSplitRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def features(self) -> list[CreatorFeatures]:
        """Every creator with the attributes the planner and the balance report use."""
        posts: dict[UUID, dict[str, int]] = defaultdict(lambda: {"INSTAGRAM": 0, "YOUTUBE": 0})
        rows = self.db.execute(
            select(CreatorContentItem.creator_id, SocialAccount.platform, func.count())
            .join(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
            .group_by(CreatorContentItem.creator_id, SocialAccount.platform))
        for creator_id, platform, count in rows:
            name = _platform(platform)
            if name in ("INSTAGRAM", "YOUTUBE"):
                posts[creator_id][name] += int(count)

        latest: dict[UUID, tuple[datetime, int | None, UUID]] = {}
        for account_id, profile_id, captured_at, followers in self.db.execute(
            select(SocialAccount.id, SocialAccount.profile_id, SocialMetricSnapshot.captured_at,
                   SocialMetricSnapshot.followers)
            .join(SocialMetricSnapshot, SocialMetricSnapshot.social_account_id == SocialAccount.id)
            .where(SocialAccount.profile_kind == "CREATOR")
        ):
            seen = latest.get(account_id)
            if seen is None or (captured_at and seen[0] and captured_at > seen[0]):
                latest[account_id] = (captured_at, followers, profile_id)
        followers: dict[UUID, int] = {}
        for _, value, profile_id in latest.values():
            if value is not None:
                followers[profile_id] = max(followers.get(profile_id, 0), int(value))

        out = []
        for p in self.db.scalars(select(CreatorProfile).order_by(CreatorProfile.id)):
            counts = posts.get(p.id, {"INSTAGRAM": 0, "YOUTUBE": 0})
            categories = list(p.categories or [])
            out.append(CreatorFeatures(
                creator_id=str(p.id),
                instagram_posts=counts["INSTAGRAM"],
                youtube_posts=counts["YOUTUBE"],
                first_category=categories[0] if categories else None,
                attributes={
                    "provenance": str(getattr(p.data_provenance, "value", p.data_provenance)),
                    "language_group": language_group(p.languages),
                    "followers_bucket": followers_bucket(followers.get(p.id)),
                    "posts_bucket": posts_bucket(counts["INSTAGRAM"] + counts["YOUTUBE"]),
                    "status": str(getattr(p.status, "value", p.status)),
                }))
        return out

    def assigned(self) -> dict[str, str]:
        """creator_id -> split, for creators already in the split."""
        return {str(cid): split for cid, split in self.db.execute(
            select(CreatorProfile.id, CreatorProfile.ml_split)
            .where(CreatorProfile.ml_split.is_not(None)))}

    def write(self, assignment: Mapping[str, str], at: datetime) -> int:
        """Set the split on creators that have none yet; returns the number of rows written."""
        written = 0
        for split in ("train", "validation", "test"):
            ids = [UUID(cid) for cid, s in assignment.items() if s == split]
            for start in range(0, len(ids), 500):
                result = self.db.execute(
                    update(CreatorProfile)
                    .where(CreatorProfile.id.in_(ids[start:start + 500]),
                           CreatorProfile.ml_split.is_(None))
                    .values(ml_split=split, ml_split_assigned_at=at,
                            updated_at=CreatorProfile.updated_at)  # not a profile edit
                    .execution_options(synchronize_session=False))
                written += result.rowcount or 0
        return written

    def clear(self) -> int:
        result = self.db.execute(
            update(CreatorProfile).where(CreatorProfile.ml_split.is_not(None))
            .values(ml_split=None, ml_split_assigned_at=None,
                    updated_at=CreatorProfile.updated_at)
            .execution_options(synchronize_session=False))
        return result.rowcount or 0
