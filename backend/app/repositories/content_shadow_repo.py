"""SQL of the shadow-mode content models (D203): candidate model versions and the catch-up queue.
Never commits; never reads or writes embeddings, summaries, clusters or matching tables."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select, text, true
from sqlalchemy.orm import Session

from app.models.brand_profile import BrandProfile
from app.models.content_intelligence import ContentItemPrediction
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import Platform
from app.models.model_version import ModelVersion
from app.models.social_account import SocialAccount
from app.models.user import User
from app.repositories.content_intelligence_repo import WORKER_LOCK_KEY

# One catch-up at a time (exclusive); writers also hold the shared worker lock so retention
# pruning never runs underneath them.
SHADOW_LOCK_KEY = 7_015_003
PLATFORMS = (Platform.INSTAGRAM, Platform.YOUTUBE)
# v1.1 is scored while it is a candidate (shadow) and after it is switched on (active): it is the
# models a worker may run, never retired ones. Switching must not stop the v1.1 scoring.
RUNNABLE = ("candidate", "active")


class ContentShadowRepository:
    def __init__(self, db: Session, *, excluded_profile_ids: Sequence[UUID] = (),
                 excluded_splits: Sequence[str] = (),
                 only_profile_ids: Sequence[UUID] | None = None) -> None:
        self.db = db
        self.excluded_profile_ids = list(excluded_profile_ids)
        self.excluded_splits = [x.strip() for x in excluded_splits if x.strip()]
        # None = every profile; a list = only these profiles (a targeted run, e.g. test users)
        self.only_profile_ids = None if only_profile_ids is None else list(only_profile_ids)

    def profile_ids_for_emails(self, emails: Sequence[str]) -> list[UUID]:
        """The creator and brand profile ids of the users with these emails (case-insensitive)."""
        wanted = [e.strip().lower() for e in emails if e.strip()]
        if not wanted:
            return []
        users = select(User.id).where(func.lower(User.email).in_(wanted))
        ids = list(self.db.scalars(select(CreatorProfile.id).where(CreatorProfile.user_id.in_(users))))
        ids += self.db.scalars(select(BrandProfile.id).where(BrandProfile.user_id.in_(users)))
        return ids

    def _not_excluded(self, stmt):
        if self.only_profile_ids is not None:
            stmt = stmt.where(SocialAccount.profile_id.in_(self.only_profile_ids))
        if self.excluded_profile_ids:
            stmt = stmt.where(SocialAccount.profile_id.notin_(self.excluded_profile_ids))
        if self.excluded_splits:
            stmt = stmt.where(
                SocialAccount.profile_id.notin_(select(CreatorProfile.id).where(
                    CreatorProfile.ml_split.in_(self.excluded_splits))),
                SocialAccount.profile_id.notin_(select(BrandProfile.id).where(
                    BrandProfile.ml_split.in_(self.excluded_splits))))
        return stmt

    # ---- model versions ----

    def by_version(self, model_version: str) -> ModelVersion | None:
        return self.db.scalar(select(ModelVersion).where(ModelVersion.model_version == model_version))

    def candidates(self, model_versions: Sequence[str]) -> list[ModelVersion]:
        if not model_versions:
            return []
        return list(self.db.scalars(select(ModelVersion).where(
            ModelVersion.model_version.in_(list(model_versions)),
            ModelVersion.status.in_(RUNNABLE))))

    def shadow_candidates(self) -> list[ModelVersion]:
        """The registered v1.1 bundles, candidate or active (one per content task when registered)."""
        return list(self.db.scalars(select(ModelVersion).where(
            ModelVersion.model_version.like("%-bundle-v1.1@%"),
            ModelVersion.status.in_(RUNNABLE))))

    def add_version(self, **fields) -> ModelVersion:
        row = ModelVersion(**fields)
        self.db.add(row)
        self.db.flush()
        return row

    # ---- the catch-up queue ----

    def _eligible(self):
        return self._not_excluded(
            select(CreatorContentItem, SocialAccount.platform)
            .join(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
            .where(SocialAccount.platform.in_(PLATFORMS)))

    def queue(self, output01_version_id: UUID, *, after: UUID | None, limit: int,
              retry_failed: bool = False) -> list[tuple[CreatorContentItem, str]]:
        """Instagram / YouTube posts with no current OUTPUT01 row of the candidate version (or a
        FAILED one with retry_failed), in id order after `after` (keyset paging)."""
        current = and_(
            ContentItemPrediction.content_item_id == CreatorContentItem.id,
            ContentItemPrediction.model_version_id == output01_version_id,
            ContentItemPrediction.output_type == "OUTPUT01",
            ContentItemPrediction.is_current == true(),
        )
        done = exists().where(current, ContentItemPrediction.status != "FAILED") if retry_failed \
            else exists().where(current)
        stmt = self._eligible().where(~done)
        if after is not None:
            stmt = stmt.where(CreatorContentItem.id > after)
        rows = self.db.execute(stmt.order_by(CreatorContentItem.id).limit(limit)).all()
        return [(item, str(platform)) for item, platform in rows]

    def scored(self, output01_version_id: UUID, *, after: UUID | None, limit: int
               ) -> list[tuple[CreatorContentItem, str, str | None]]:
        """Posts that already have a current, non-FAILED OUTPUT01 row of the candidate version,
        with that row's input_hash (the revision pass compares it with the caption's now)."""
        stmt = (select(CreatorContentItem, SocialAccount.platform, ContentItemPrediction.input_hash)
                .join(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
                .join(ContentItemPrediction, and_(
                    ContentItemPrediction.content_item_id == CreatorContentItem.id,
                    ContentItemPrediction.model_version_id == output01_version_id,
                    ContentItemPrediction.output_type == "OUTPUT01",
                    ContentItemPrediction.is_current == true(),
                    ContentItemPrediction.status != "FAILED"))
                .where(SocialAccount.platform.in_(PLATFORMS)))
        stmt = self._not_excluded(stmt)
        if after is not None:
            stmt = stmt.where(CreatorContentItem.id > after)
        rows = self.db.execute(stmt.order_by(CreatorContentItem.id).limit(limit)).all()
        return [(item, str(platform), digest) for item, platform, digest in rows]

    def counts(self, version_ids: dict[str, UUID]) -> dict[str, int]:
        """Eligible posts, and current rows per output type of the candidate versions."""
        out = {"eligible_posts": int(self.db.scalar(
            select(func.count()).select_from(self._eligible().subquery())) or 0)}
        for output_type, vid in version_ids.items():
            rows = self.db.execute(
                select(ContentItemPrediction.status, func.count())
                .where(ContentItemPrediction.model_version_id == vid,
                       ContentItemPrediction.output_type == output_type,
                       ContentItemPrediction.is_current == true())
                .group_by(ContentItemPrediction.status)).all()
            out.update({f"{output_type.lower()}_{status.lower()}": int(n) for status, n in rows})
        return out

    def failed_or_missing(self, output01_version_id: UUID) -> int:
        current = and_(
            ContentItemPrediction.content_item_id == CreatorContentItem.id,
            ContentItemPrediction.model_version_id == output01_version_id,
            ContentItemPrediction.output_type == "OUTPUT01",
            ContentItemPrediction.is_current == true(),
        )
        stmt = self._eligible().where(or_(~exists().where(current),
                                          exists().where(current, ContentItemPrediction.status == "FAILED")))
        return int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)

    # ---- locks (PostgreSQL; other databases, e.g. the unit-test SQLite, have none) ----

    def _postgres(self) -> bool:
        return self.db.get_bind().dialect.name == "postgresql"

    def try_lock(self) -> bool:
        if not self._postgres():
            return True
        if not self.db.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": SHADOW_LOCK_KEY}):
            return False
        self.db.execute(text("SELECT pg_advisory_lock_shared(:k)"), {"k": WORKER_LOCK_KEY})
        return True

    def release_lock(self) -> None:
        if self._postgres():
            self.db.execute(text("SELECT pg_advisory_unlock_shared(:k)"), {"k": WORKER_LOCK_KEY})
            self.db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": SHADOW_LOCK_KEY})
