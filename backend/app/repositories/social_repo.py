"""Repository for social_accounts, social_metric_snapshots, creator_content_items and
social_connections.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.creator_content_item import CreatorContentItem
from app.models.enums import InitiatedBy, Platform
from app.models.social_account import SocialAccount
from app.models.social_connection import SocialConnection
from app.models.social_metric_snapshot import SocialMetricSnapshot

# sync_status of an account the creator disconnected. Its numbers stay, dated.
DISCONNECTED = "DISCONNECTED"


class SocialRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- social_accounts ----------------------------------------------------

    def list_connected_accounts(self, creator_id: UUID) -> list[SocialAccount]:
        stmt = (
            select(SocialAccount)
            .where(
                SocialAccount.profile_kind == InitiatedBy.CREATOR,
                SocialAccount.profile_id == creator_id,
                SocialAccount.sync_status != DISCONNECTED,
                SocialAccount.platform != Platform.MANUAL,
            )
            .order_by(SocialAccount.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def get_account(self, account_id: UUID) -> SocialAccount | None:
        return self._db.get(SocialAccount, account_id)

    # ---- social_metric_snapshots --------------------------------------------

    def latest_snapshots(self, account_ids: Sequence[UUID]) -> dict[UUID, SocialMetricSnapshot]:
        if not account_ids:
            return {}
        newest = (
            select(
                SocialMetricSnapshot.social_account_id,
                func.max(SocialMetricSnapshot.captured_at).label("captured_at"),
            )
            .where(SocialMetricSnapshot.social_account_id.in_(account_ids))
            .group_by(SocialMetricSnapshot.social_account_id)
            .subquery()
        )
        stmt = select(SocialMetricSnapshot).join(
            newest,
            (SocialMetricSnapshot.social_account_id == newest.c.social_account_id)
            & (SocialMetricSnapshot.captured_at == newest.c.captured_at),
        )
        return {row.social_account_id: row for row in self._db.execute(stmt).scalars()}

    def latest_followers_by_platform(
        self, creator_ids: Sequence[UUID]
    ) -> dict[UUID, dict[str, int]]:
        """Newest follower count per (creator, platform) over the creators' accounts.

        Disconnected accounts still count: their numbers stay, dated.
        """
        if not creator_ids:
            return {}
        newest = (
            select(
                SocialMetricSnapshot.social_account_id,
                func.max(SocialMetricSnapshot.captured_at).label("captured_at"),
            )
            .join(SocialAccount, SocialAccount.id == SocialMetricSnapshot.social_account_id)
            .where(
                SocialAccount.profile_kind == InitiatedBy.CREATOR,
                SocialAccount.profile_id.in_(creator_ids),
            )
            .group_by(SocialMetricSnapshot.social_account_id)
            .subquery()
        )
        stmt = (
            select(SocialAccount.profile_id, SocialAccount.platform, SocialMetricSnapshot.followers)
            .join(newest, newest.c.social_account_id == SocialMetricSnapshot.social_account_id)
            .join(SocialAccount, SocialAccount.id == SocialMetricSnapshot.social_account_id)
            .where(SocialMetricSnapshot.captured_at == newest.c.captured_at)
        )
        followers: dict[UUID, dict[str, int]] = {}
        for creator_id, platform, count in self._db.execute(stmt):
            if count is None:
                continue
            per_platform = followers.setdefault(creator_id, {})
            key = Platform(platform).value
            per_platform[key] = max(per_platform.get(key, 0), int(count))
        return followers

    # ---- creator_content_items ----------------------------------------------

    def brand_mentions(
        self, creator_ids: Sequence[UUID], since: datetime
    ) -> dict[UUID, list[CreatorContentItem]]:
        """Posts with a resolved brand_entity published on or after ``since`` (rule R8)."""
        if not creator_ids:
            return {}
        stmt = select(CreatorContentItem).where(
            CreatorContentItem.creator_id.in_(creator_ids),
            CreatorContentItem.brand_entity.is_not(None),
            CreatorContentItem.published_at >= since,
        )
        mentions: dict[UUID, list[CreatorContentItem]] = {}
        for item in self._db.execute(stmt).scalars():
            mentions.setdefault(item.creator_id, []).append(item)
        return mentions

    def recent_captions(self, creator_id: UUID, limit: int) -> list[str]:
        """Newest captions first, for the creator representation's source text."""
        stmt = (
            select(CreatorContentItem.caption)
            .where(
                CreatorContentItem.creator_id == creator_id,
                CreatorContentItem.caption.is_not(None),
                CreatorContentItem.caption != "",
            )
            .order_by(CreatorContentItem.published_at.desc().nulls_last())
            .limit(limit)
        )
        return [caption for caption in self._db.execute(stmt).scalars()]

    def content_counts(self, account_ids: Sequence[UUID]) -> dict[UUID, int]:
        if not account_ids:
            return {}
        stmt = (
            select(CreatorContentItem.social_account_id, func.count())
            .where(CreatorContentItem.social_account_id.in_(account_ids))
            .group_by(CreatorContentItem.social_account_id)
        )
        return {account_id: count for account_id, count in self._db.execute(stmt).all()}

    def content_for_analysis(
        self, creator_id: UUID, account_ids: Sequence[UUID]
    ) -> list[tuple[CreatorContentItem, Platform | None]]:
        """Every post of the creator's connected accounts, with its platform."""
        if not account_ids:
            return []
        stmt = (
            select(CreatorContentItem, SocialAccount.platform)
            .join(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
            .where(
                CreatorContentItem.creator_id == creator_id,
                CreatorContentItem.social_account_id.in_(account_ids),
            )
        )
        return [(item, platform) for item, platform in self._db.execute(stmt).all()]

    def content_page(
        self,
        creator_id: UUID,
        *,
        platform: Platform | None,
        limit: int,
        offset: int,
    ) -> tuple[list[tuple[CreatorContentItem, Platform | None]], int]:
        """The creator's posts, newest first, with their platform and the total count."""
        conditions = [CreatorContentItem.creator_id == creator_id]
        if platform is not None:
            conditions.append(SocialAccount.platform == platform)
        base = (
            select(CreatorContentItem, SocialAccount.platform)
            .outerjoin(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
            .where(*conditions)
        )
        total = self._db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
        stmt = (
            base.order_by(
                CreatorContentItem.published_at.desc().nulls_last(), CreatorContentItem.id
            )
            .limit(limit)
            .offset(offset)
        )
        return [
            (item, account_platform) for item, account_platform in self._db.execute(stmt)
        ], total

    # ---- social_connections -------------------------------------------------

    def add_connection(self, connection: SocialConnection) -> SocialConnection:
        self._db.add(connection)
        self._db.flush()
        return connection

    def get_connection(self, connection_id: UUID) -> SocialConnection | None:
        return self._db.get(SocialConnection, connection_id)

    def get_connection_by_state(self, state: str) -> SocialConnection | None:
        stmt = select(SocialConnection).where(SocialConnection.oauth_state == state)
        return self._db.execute(stmt).scalar_one_or_none()
