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


def is_caption_count_criterion(criterion: Any) -> bool:
    """True for the `position <= 10` criterion of `SearchRepository.documents` (the creator caption sample)."""
    import operator

    from sqlalchemy.sql.elements import BinaryExpression, BindParameter

    return (isinstance(criterion, BinaryExpression) and criterion.operator is operator.le
            and getattr(criterion.left, "name", None) == "position" and isinstance(criterion.right, BindParameter)
            and criterion.right.value == 10)


@contextmanager
def caption_count(db: Session, n: int) -> Iterator[Counter]:
    """For this session only, rewrite the caption-count criterion `position <= 10` to `position <= n` (M35)."""
    from sqlalchemy import event

    rewritten: Counter = Counter()

    def rewrite(state: Any) -> None:
        if not state.is_select:
            return
        criteria = tuple(getattr(state.statement, "_where_criteria", ()))
        if not any(is_caption_count_criterion(c) for c in criteria):
            return
        statement = state.statement._generate()
        statement._where_criteria = tuple(c.left <= n if is_caption_count_criterion(c) else c for c in criteria)
        state.statement = statement
        rewritten["position <= 10"] += 1

    event.listen(db, "do_orm_execute", rewrite)
    try:
        yield rewritten
    finally:
        event.remove(db, "do_orm_execute", rewrite)


def creator_documents(db: Session, creator_ids: set[uuid.UUID], captions: int) -> tuple[list[Any], dict[str, int]]:
    """Full-coverage creator search documents (M34 filters bypassed) with `captions` newest captions (M35)."""
    from app.repositories.search_repo import SearchRepository
    from app.schemas.search import SearchKind

    read_only(db)
    with without_live_status_filters(db) as removed, caption_count(db, captions) as rewritten:
        docs = SearchRepository(db).documents(kinds={SearchKind.CREATOR},
                                              entity_ids={(SearchKind.CREATOR, c) for c in creator_ids})
    db.rollback()
    return docs, {**dict(sorted(removed.items())), **dict(rewritten)}


def labelled_pairs(db: Session) -> list[Any]:
    """(label_source, ml_split, campaign_id, creator_id) of every pair label."""
    read_only(db)
    rows = db.execute(text("SELECT label_source, ml_split, campaign_id, creator_id FROM pair_labels "
                           "ORDER BY label_source, campaign_id, creator_id")).all()
    db.rollback()
    return rows


def harness_universe(db: Session) -> dict[str, Any]:
    """Campaigns with requirements and their split (the brand's split), and every creator's split."""
    read_only(db)
    campaigns = db.execute(text(
        "SELECT c.id::text AS campaign_id, b.ml_split FROM campaigns c "
        "JOIN brand_profiles b ON b.id = c.brand_profile_id "
        "JOIN campaign_requirements r ON r.campaign_id = c.id ORDER BY c.id")).all()
    creators = db.execute(text("SELECT id::text AS creator_id, ml_split FROM creator_profiles ORDER BY id")).all()
    db.rollback()
    return {"campaigns": [(r.campaign_id, r.ml_split) for r in campaigns],
            "creators": [(r.creator_id, r.ml_split) for r in creators]}


def campaign_loader(db: Session, config: Any) -> Any:
    """load(campaign_id, creator_ids) -> CampaignInputs as the harness loads them (facts as stored), or None."""
    from app.services import eligibility_v4 as rules
    from app.services.pair_scoring import PairScoringService

    read_only(db)
    service = PairScoringService(db, config)

    def load(campaign_id: uuid.UUID, creator_ids: Sequence[uuid.UUID]) -> Any:
        try:
            return service.campaign_inputs(campaign_id, creator_ids=list(creator_ids), require_confirmed=False)
        except (KeyError, rules.EligibilityV4Error):
            return None

    return load
