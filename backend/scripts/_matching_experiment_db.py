"""Read-only database reads of the matching experiment (the CLI edge; app.ml never imports the ORM).

Every function takes a session opened by `scripts.matching_experiment._local_session` (local host
checked by the experiment's db_guard) and makes its transaction read-only before reading.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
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


# Full-coverage search documents: production's own builder without the live-status filter (M34).
LIVE_STATUS_COLUMNS = frozenset({("campaigns", "status"), ("campaigns", "is_discoverable"),
                                 ("brand_profiles", "is_discoverable"),
                                 ("campaign_requirements", "confirmed_at"),
                                 ("creator_profiles", "is_discoverable")})


def is_live_status_filter(criterion: Any) -> bool:
    """True when every column a WHERE criterion tests is a live-status column (and it tests at least one)."""
    from sqlalchemy.sql import visitors
    from sqlalchemy.sql.schema import Column

    columns = {(c.table.name, c.name) for c in visitors.iterate(criterion) if isinstance(c, Column)}
    return bool(columns) and columns <= LIVE_STATUS_COLUMNS


@contextmanager
def without_live_status_filters(db: Session) -> Iterator[Counter]:
    """For this session only, drop the live-status WHERE criteria from every ORM SELECT; counts what was dropped."""
    from sqlalchemy import event

    removed: Counter = Counter()

    def strip(state: Any) -> None:
        if not state.is_select:
            return
        criteria = tuple(getattr(state.statement, "_where_criteria", ()))
        kept = tuple(c for c in criteria if not is_live_status_filter(c))
        if len(kept) == len(criteria):
            return
        for c in criteria:
            if is_live_status_filter(c):
                removed[str(c)] += 1
        statement = state.statement._generate()
        statement._where_criteria = kept
        state.statement = statement

    event.listen(db, "do_orm_execute", strip)
    try:
        yield removed
    finally:
        event.remove(db, "do_orm_execute", strip)


def search_documents_full(db: Session, entity_ids: set[tuple[Any, uuid.UUID]]) -> tuple[list[Any], dict[str, int]]:
    """SearchRepository.documents for these creators / campaigns with the live-status filter bypassed."""
    from app.repositories.search_repo import SearchRepository
    from app.schemas.search import SearchKind

    read_only(db)
    with without_live_status_filters(db) as removed:
        docs = SearchRepository(db).documents(kinds={SearchKind.CREATOR, SearchKind.CAMPAIGN}, entity_ids=entity_ids)
    db.rollback()
    return docs, dict(sorted(removed.items()))


def labelled_pairs(db: Session) -> list[Any]:
    """(label_source, ml_split, campaign_id, creator_id) of every pair label."""
    read_only(db)
    rows = db.execute(text("SELECT label_source, ml_split, campaign_id, creator_id FROM pair_labels "
                           "ORDER BY label_source, campaign_id, creator_id")).all()
    db.rollback()
    return rows
