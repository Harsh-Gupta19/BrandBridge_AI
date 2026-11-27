"""Repository for wall_posts, wall_comments, wall_reactions and wall_follows.

The feed is a boring query (Build Manual Part 5): PUBLISHED posts, newest first, keyset
paginated on (created_at, id), optionally narrowed to a kind, a topic or a set of followed
profiles. No ranking, nothing from ml/.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models.wall_comment import WallComment
from app.models.wall_follow import WallFollow
from app.models.wall_post import WallPost
from app.models.wall_reaction import WallReaction

PUBLISHED = "PUBLISHED"
CLOSED = "CLOSED"  # an open call its author closed: still readable, no longer taking replies
LIVE = (PUBLISHED, CLOSED)  # what other people can read
FOLLOWERS = "FOLLOWERS"


class WallRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- posts -----------------------------------------------------------------------

    def get(self, post_id: UUID) -> WallPost | None:
        return self._db.get(WallPost, post_id)

    def add(self, post: WallPost) -> WallPost:
        self._db.add(post)
        self._db.flush()
        return post

    def feed(
        self,
        *,
        kind: str | None = None,
        topic: str | None = None,
        author_profile_ids: Sequence[UUID] | None = None,
        before: tuple[datetime, UUID] | None = None,
        limit: int = 20,
        viewer_user_id: UUID | None = None,
        viewer_follows: Sequence[UUID] = (),
    ) -> list[WallPost]:
        """``limit`` PUBLISHED posts older than ``before`` (created_at, id), newest first.
        ``author_profile_ids`` narrows to followed profiles; an empty list means nothing."""
        stmt = select(WallPost).where(WallPost.status.in_(LIVE))
        stmt = stmt.where(self._audience_clause(viewer_user_id, viewer_follows))
        if kind:
            stmt = stmt.where(WallPost.post_kind == kind)
        if author_profile_ids is not None:
            if not author_profile_ids:
                return []
            stmt = stmt.where(WallPost.author_profile_id.in_(list(author_profile_ids)))
        if before is not None:
            created_at, post_id = before
            stmt = stmt.where(
                or_(
                    WallPost.created_at < created_at,
                    and_(WallPost.created_at == created_at, WallPost.id < post_id),
                )
            )
        stmt = stmt.order_by(WallPost.created_at.desc(), WallPost.id.desc())
        rows = list(self._db.execute(stmt.limit(limit * 3 if topic else limit)).scalars())
        if topic:
            wanted = topic.strip().lower()
            rows = [p for p in rows if wanted in [t.lower() for t in (p.topics or [])]][:limit]
        return rows

    @staticmethod
    def _audience_clause(viewer_user_id: UUID | None, viewer_follows: Sequence[UUID]):
        """Followers-only posts reach their author and the people who follow the author."""
        allowed = [WallPost.visibility != FOLLOWERS]
        if viewer_user_id is not None:
            allowed.append(WallPost.author_user_id == viewer_user_id)
        if viewer_follows:
            allowed.append(WallPost.author_profile_id.in_(list(viewer_follows)))
        return or_(*allowed)

    def kind_counts(
        self, viewer_user_id: UUID | None = None, viewer_follows: Sequence[UUID] = ()
    ) -> dict[str, int]:
        stmt = (
            select(WallPost.post_kind, func.count())
            .where(WallPost.status.in_(LIVE))
            .where(self._audience_clause(viewer_user_id, viewer_follows))
            .group_by(WallPost.post_kind)
        )
        return {kind: int(n) for kind, n in self._db.execute(stmt).all()}

    def published_since(self, since: datetime) -> list[WallPost]:
        stmt = select(WallPost).where(WallPost.status == PUBLISHED, WallPost.created_at >= since)
        return list(self._db.execute(stmt).scalars())

    def recent_authors(self, limit: int = 50) -> list[tuple[str, UUID]]:
        """(role, profile id) of the authors of the newest posts, newest first, distinct."""
        stmt = (
            select(WallPost.author_role, WallPost.author_profile_id)
            .where(WallPost.status == PUBLISHED)
            .order_by(WallPost.created_at.desc())
            .limit(limit * 4)
        )
        out: list[tuple[str, UUID]] = []
        for role, profile_id in self._db.execute(stmt).all():
            key = (str(getattr(role, "value", role)), profile_id)
            if key not in out:
                out.append(key)
        return out[:limit]

    def post_count(self, profile_id: UUID) -> int:
        stmt = select(func.count()).where(
            WallPost.author_profile_id == profile_id, WallPost.status == PUBLISHED
        )
        return int(self._db.execute(stmt).scalar_one())

    def follower_count(self, profile_id: UUID) -> int:
        stmt = select(func.count()).where(WallFollow.followed_profile_id == profile_id)
        return int(self._db.execute(stmt).scalar_one())

    def open_calls(self, exclude: UUID | None = None, limit: int = 3) -> list[WallPost]:
        stmt = (
            select(WallPost)
            .where(
                WallPost.status == PUBLISHED,
                WallPost.post_kind == "OPEN_CALL",
                WallPost.linked_campaign_id.is_not(None),
                WallPost.visibility != FOLLOWERS,
            )
            .order_by(WallPost.created_at.desc())
            .limit(limit + 1)
        )
        rows = [p for p in self._db.execute(stmt).scalars() if p.id != exclude]
        return rows[:limit]

    def posts_by_user(self, user_id: UUID, limit: int = 50) -> list[WallPost]:
        stmt = (
            select(WallPost)
            .where(WallPost.author_user_id == user_id)
            .order_by(WallPost.created_at.desc())
            .limit(limit)
        )
        return list(self._db.execute(stmt).scalars())

    def comments_by_user(self, user_id: UUID, limit: int = 50) -> list[WallComment]:
        stmt = (
            select(WallComment)
            .where(WallComment.author_user_id == user_id, WallComment.status == PUBLISHED)
            .order_by(WallComment.created_at.desc())
            .limit(limit)
        )
        return list(self._db.execute(stmt).scalars())

    # ---- comments --------------------------------------------------------------------

    def first_comment(self, post_id: UUID) -> WallComment | None:
        stmt = (
            select(WallComment)
            .where(WallComment.post_id == post_id, WallComment.status == PUBLISHED)
            .order_by(WallComment.created_at, WallComment.id)
            .limit(1)
        )
        return self._db.execute(stmt).scalars().first()

    def comments(self, post_id: UUID) -> list[WallComment]:
        stmt = (
            select(WallComment)
            .where(WallComment.post_id == post_id, WallComment.status == PUBLISHED)
            .order_by(WallComment.created_at, WallComment.id)
        )
        return list(self._db.execute(stmt).scalars())

    def add_comment(self, comment: WallComment) -> WallComment:
        self._db.add(comment)
        self._db.flush()
        return comment

    # ---- reactions (idempotent on the composite key) -----------------------------------

    def has_reaction(self, post_id: UUID, user_id: UUID) -> bool:
        return self._db.get(WallReaction, (post_id, user_id)) is not None

    def add_reaction(self, post_id: UUID, user_id: UUID) -> bool:
        """True when a row was inserted; False when it was already there."""
        if self.has_reaction(post_id, user_id):
            return False
        self._db.add(WallReaction(post_id=post_id, user_id=user_id))
        self._db.flush()
        return True

    def remove_reaction(self, post_id: UUID, user_id: UUID) -> bool:
        row = self._db.get(WallReaction, (post_id, user_id))
        if row is None:
            return False
        self._db.delete(row)
        self._db.flush()
        return True

    def reacted_post_ids(self, user_id: UUID, post_ids: Sequence[UUID]) -> set[UUID]:
        if not post_ids:
            return set()
        stmt = select(WallReaction.post_id).where(
            WallReaction.user_id == user_id, WallReaction.post_id.in_(list(post_ids))
        )
        return {row[0] for row in self._db.execute(stmt)}

    # ---- follows (idempotent on the composite key) -------------------------------------

    def follows_of(self, user_id: UUID) -> list[WallFollow]:
        stmt = select(WallFollow).where(WallFollow.follower_user_id == user_id)
        return list(self._db.execute(stmt).scalars())

    def follow(self, user_id: UUID, profile_id: UUID, kind: str) -> bool:
        if self._db.get(WallFollow, (user_id, profile_id)) is not None:
            return False
        self._db.add(
            WallFollow(follower_user_id=user_id, followed_profile_id=profile_id, followed_kind=kind)
        )
        self._db.flush()
        return True

    def unfollow(self, user_id: UUID, profile_id: UUID) -> bool:
        row = self._db.get(WallFollow, (user_id, profile_id))
        if row is None:
            return False
        self._db.delete(row)
        self._db.flush()
        return True

    # ---- activity on my posts (A06 notifications) ----------------------------------------

    def comments_on_profile_posts(
        self, profile_id: UUID, exclude_user_id: UUID, limit: int = 30
    ) -> list[tuple[WallComment, WallPost]]:
        """Comments others left on this profile's live posts, newest first."""
        stmt = (
            select(WallComment, WallPost)
            .join(WallPost, WallPost.id == WallComment.post_id)
            .where(
                WallPost.author_profile_id == profile_id,
                WallPost.status == PUBLISHED,
                WallComment.status == PUBLISHED,
                WallComment.author_user_id != exclude_user_id,
            )
            .order_by(WallComment.created_at.desc())
            .limit(limit)
        )
        return [(c, p) for c, p in self._db.execute(stmt).all()]

    def reactions_on_profile_posts(
        self, profile_id: UUID, exclude_user_id: UUID, limit: int = 30
    ) -> list[tuple[WallReaction, WallPost]]:
        """Reactions others gave this profile's live posts, newest first."""
        stmt = (
            select(WallReaction, WallPost)
            .join(WallPost, WallPost.id == WallReaction.post_id)
            .where(
                WallPost.author_profile_id == profile_id,
                WallPost.status == PUBLISHED,
                WallReaction.user_id != exclude_user_id,
            )
            .order_by(WallReaction.created_at.desc())
            .limit(limit)
        )
        return [(r, p) for r, p in self._db.execute(stmt).all()]

    def followers_of(self, profile_id: UUID, limit: int = 30) -> list[WallFollow]:
        """Who follows this profile, newest first."""
        stmt = (
            select(WallFollow)
            .where(WallFollow.followed_profile_id == profile_id)
            .order_by(WallFollow.created_at.desc())
            .limit(limit)
        )
        return list(self._db.execute(stmt).scalars())
