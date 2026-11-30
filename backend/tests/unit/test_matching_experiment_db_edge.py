"""The CLI edge's live-status filter bypass: only the live-status criteria are dropped, for one session only."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from scripts import _matching_experiment_db as edge


class _Base(DeclarativeBase):
    pass


class _Campaign(_Base):
    __tablename__ = "campaigns"
    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(sa.String(16))
    is_discoverable: Mapped[bool] = mapped_column(sa.Boolean)
    title: Mapped[str] = mapped_column(sa.String(32))


def _session() -> Session:
    engine = sa.create_engine("sqlite://")
    _Base.metadata.create_all(engine)
    db = Session(engine)
    db.add_all([_Campaign(id=1, status="PUBLISHED", is_discoverable=True, title="a"),
                _Campaign(id=2, status="DRAFT", is_discoverable=False, title="b"),
                _Campaign(id=3, status="DRAFT", is_discoverable=True, title="skip")])
    db.commit()
    return db


def _query():
    return (sa.select(_Campaign.id).where(_Campaign.status == "PUBLISHED", _Campaign.is_discoverable.is_(True),
                                          _Campaign.title != "skip").order_by(_Campaign.id))


def test_only_the_live_status_criteria_are_dropped():
    db = _session()
    assert db.scalars(_query()).all() == [1]
    with edge.without_live_status_filters(db) as removed:
        assert db.scalars(_query()).all() == [1, 2]  # the title criterion is kept
    assert sum(removed.values()) == 2
    assert db.scalars(_query()).all() == [1]  # the hook is gone afterwards


def test_a_criterion_mixing_live_and_other_columns_is_kept():
    mixed = sa.or_(_Campaign.status == "PUBLISHED", _Campaign.title == "b")
    assert not edge.is_live_status_filter(mixed)
    assert edge.is_live_status_filter(_Campaign.is_discoverable.is_(True))
    assert not edge.is_live_status_filter(sa.false())
