"""Read-only database reads of the matching experiment (the CLI edge; app.ml never imports the ORM).

Every function takes a session opened by `scripts.matching_experiment._local_session` (local host
checked by the experiment's db_guard) and makes its transaction read-only before reading.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session


def read_only(db: Session) -> None:
    """Make the current transaction read-only; refuse if it is not."""
    db.execute(text("SET TRANSACTION READ ONLY"))
    if db.execute(text("SHOW transaction_read_only")).scalar() != "on":
        raise SystemExit("the session is not read-only; refusing")


def post_fact_inputs(db: Session) -> tuple[list[Any], dict[Any, Any], dict[Any, Any]]:
    """(post rows, latest followers per account, platform per account), as ContentClusterService reads them."""
    from app.models.creator_content_item import CreatorContentItem
    from app.models.social_account import SocialAccount
    from app.repositories.social_repo import SocialRepository

    read_only(db)
    items = db.execute(select(CreatorContentItem.id, CreatorContentItem.creator_id,
                              CreatorContentItem.social_account_id, CreatorContentItem.view_count,
                              CreatorContentItem.like_count, CreatorContentItem.comment_count,
                              CreatorContentItem.share_count).order_by(CreatorContentItem.id)).all()
    account_ids = sorted({r.social_account_id for r in items if r.social_account_id})
    snapshots = SocialRepository(db).latest_snapshots(account_ids)
    followers = {account_id: snapshot.followers for account_id, snapshot in snapshots.items()}
    platforms = {a.id: str(getattr(a.platform, "value", a.platform))
                 for a in db.execute(select(SocialAccount).where(SocialAccount.id.in_(account_ids))).scalars()}
    db.rollback()
    return items, followers, platforms


def content_items(db: Session, post_ids: Sequence[str]) -> list[Any]:
    """The posts' rows (for the production fallback text), detached from the session."""
    from app.models.creator_content_item import CreatorContentItem

    if not post_ids:
        return []
    read_only(db)
    rows = db.execute(select(CreatorContentItem).where(
        CreatorContentItem.id.in_([uuid.UUID(p) for p in post_ids]))).scalars().all()
    db.expunge_all()
    return list(rows)


def search_documents(db: Session) -> list[Any]:
    """Production search documents for creators and campaigns (SearchRepository.documents)."""
    from app.repositories.search_repo import SearchRepository
    from app.schemas.search import SearchKind

    read_only(db)
    docs = SearchRepository(db).documents(kinds={SearchKind.CREATOR, SearchKind.CAMPAIGN})
    db.rollback()
    return docs
