"""SQL of the shadow-mode content models (D203): candidate model versions and the catch-up queue.
Never commits; never reads or writes embeddings, summaries, clusters or matching tables."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select, text
from sqlalchemy.orm import Session

from app.models.content_intelligence import ContentItemPrediction
from app.models.creator_content_item import CreatorContentItem
from app.models.enums import Platform
from app.models.model_version import ModelVersion
from app.models.social_account import SocialAccount
from app.repositories.content_intelligence_repo import WORKER_LOCK_KEY

# One catch-up at a time (exclusive); writers also hold the shared worker lock so retention
# pruning never runs underneath them.
SHADOW_LOCK_KEY = 7_015_003
PLATFORMS = (Platform.INSTAGRAM, Platform.YOUTUBE)


class ContentShadowRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ---- model versions ----

    def by_version(self, model_version: str) -> ModelVersion | None:
        return self.db.scalar(select(ModelVersion).where(ModelVersion.model_version == model_version))

    def candidates(self, model_versions: Sequence[str]) -> list[ModelVersion]:
        if not model_versions:
            return []
        return list(self.db.scalars(select(ModelVersion).where(
            ModelVersion.model_version.in_(list(model_versions)),
            ModelVersion.status == "candidate")))

    def add_version(self, **fields) -> ModelVersion:
        row = ModelVersion(**fields)
        self.db.add(row)
        self.db.flush()
        return row

    # ---- the catch-up queue ----

    def _eligible(self):
        return (select(CreatorContentItem, SocialAccount.platform)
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
            ContentItemPrediction.is_current.is_(True),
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
                    ContentItemPrediction.is_current.is_(True),
                    ContentItemPrediction.status != "FAILED"))
                .where(SocialAccount.platform.in_(PLATFORMS)))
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
                       ContentItemPrediction.is_current.is_(True))
                .group_by(ContentItemPrediction.status)).all()
            out.update({f"{output_type.lower()}_{status.lower()}": int(n) for status, n in rows})
        return out

    def failed_or_missing(self, output01_version_id: UUID) -> int:
        current = and_(
            ContentItemPrediction.content_item_id == CreatorContentItem.id,
            ContentItemPrediction.model_version_id == output01_version_id,
            ContentItemPrediction.output_type == "OUTPUT01",
            ContentItemPrediction.is_current.is_(True),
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
