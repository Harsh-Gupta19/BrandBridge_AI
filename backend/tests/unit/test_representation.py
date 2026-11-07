"""Creator representations: the source text, and the service with a fake encoder on SQLite.

pytest tests/unit/test_representation.py
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.ai.embeddings.encoder import EMBEDDING_DIMENSIONS
from app.database.base import Base
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.enums import DataProvenance
from app.models.user import User
from app.services.representation import (
    MAX_CAPTIONS,
    RepresentationService,
    build_source_text,
    representation_version,
)

TABLES = {"users", "creator_profiles", "creator_preferences", "creator_content_items",
          "creator_representations"}  # fmt: skip


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type, _compiler, **_kwargs):
    return "JSON"


@compiles(VECTOR, "sqlite")
def compile_vector_sqlite(_type, _compiler, **_kwargs):
    # pgvector serialises a vector as "[0.1,0.2,...]"; plain text is enough off Postgres.
    return "TEXT"


class FakeEncoder:
    """Deterministic unit vectors: the first dimension encodes the text length."""

    name = "fake/test-encoder"
    dimensions = EMBEDDING_DIMENSIONS

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def encode(self, texts: Sequence[str], *, batch_size: int = 64) -> list[list[float]]:
        self.calls.append(list(texts))
        out = []
        for text in texts:
            vector = [0.0] * EMBEDDING_DIMENSIONS
            vector[0] = 1.0
            vector[1] = float(len(text) % 7)
            norm = math.sqrt(sum(v * v for v in vector))
            out.append([v / norm for v in vector])
        return out


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )

    tables = [t for name, t in Base.metadata.tables.items() if name in TABLES]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with factory() as session:
        yield session
    engine.dispose()


def profile(db: Session, name: str, **fields) -> CreatorProfile:
    user = User(email=f"{name}@example.com", hashed_password="x", is_active=True, status="ACTIVE")
    db.add(user)
    db.flush()
    row = CreatorProfile(
        user_id=user.id,
        display_name=name,
        completeness_score=Decimal("0.5"),
        **fields,
    )
    db.add(row)
    db.flush()
    return row


# ---- source text -----------------------------------------------------------------------------


def test_source_text_is_assembled_in_a_fixed_order_and_skips_blanks() -> None:
    row = CreatorProfile(
        display_name="Priya",
        headline="Millet recipes",
        bio="  Home cook from Pune.  ",
        categories=["food", "nutrition"],
        content_topics=[],
        languages=["en", "hi"],
        content_formats={"REEL": 0.6},
    )
    prefs = CreatorPreference(values_statement="No miracle claims.")
    text = build_source_text(row, prefs, ["Dosa day! #millets", "", "  "])
    assert text == (
        "Millet recipes \nHome cook from Pune. \nfood nutrition \nen hi \n"
        "No miracle claims. \nDosa day! #millets"
    )


def test_source_text_trims_captions_and_their_count() -> None:
    row = CreatorProfile(display_name="x", categories=[], content_topics=[], languages=[])
    captions = ["a" * 500] + [f"post {i}" for i in range(50)]
    text = build_source_text(row, None, captions)
    assert text.startswith("a" * 280 + " post 0")
    assert "post 28" in text and "post 29" not in text  # 1 long + 29 short = MAX_CAPTIONS
    assert MAX_CAPTIONS == 30


def test_empty_profile_gives_empty_text() -> None:
    row = CreatorProfile(display_name="x", categories=[], content_topics=[], languages=[])
    assert build_source_text(row, None, []) == ""


def test_representation_version_fits_the_column() -> None:
    version = representation_version("BAAI/bge-small-en-v1.5", datetime(2026, 11, 2, tzinfo=UTC))
    assert version == "bge-small-en-v1.5/2026-11-02"
    assert len(representation_version("org/" + "m" * 60)) <= 32


# ---- service ---------------------------------------------------------------------------------


def current(db: Session, creator_id) -> CreatorRepresentation:
    return db.execute(
        select(CreatorRepresentation).where(
            CreatorRepresentation.creator_id == creator_id,
            CreatorRepresentation.is_current.is_(True),
        )
    ).scalar_one()


def test_rebuild_writes_a_current_row_with_text_vector_and_topics(db: Session) -> None:
    priya = profile(
        db,
        "priya",
        bio="Home cook",
        categories=["food"],
        languages=["en"],
        content_topics=["millets"],
    )
    for i in range(3):
        db.add(
            CreatorContentItem(
                creator_id=priya.id,
                external_content_id=f"p{i}",
                caption=f"caption {i}",
                data_provenance=DataProvenance.PUBLIC_OBSERVABLE,
                published_at=datetime.now(UTC) - timedelta(days=i),
            )
        )
    empty = profile(db, "blank", categories=[], languages=[], content_topics=[])
    db.commit()
    encoder = FakeEncoder()

    report = RepresentationService(db, encoder).rebuild()

    assert report.built == [priya.id]
    assert report.skipped_empty == [empty.id]
    row = current(db, priya.id)
    assert row.encoder_name == "fake/test-encoder"
    assert row.representation_version == report.version
    assert row.source_text.startswith("Home cook \nfood \nmillets \nen \ncaption 0 caption 1")
    assert len(row.overall_embedding) == EMBEDDING_DIMENSIONS
    assert row.topic_metadata["categories"] == ["food"]
    assert encoder.calls == [[row.source_text]]


def test_rebuild_keeps_history_and_swaps_current(db: Session) -> None:
    priya = profile(db, "priya", bio="Home cook", categories=[], languages=[], content_topics=[])
    db.commit()
    service = RepresentationService(db, FakeEncoder())

    first = service.rebuild(version="fake/v1")
    priya.bio = "Home cook and runner"
    db.commit()
    second = service.rebuild(version="fake/v2")

    assert first.built == [priya.id] and second.built == [priya.id]
    rows = list(
        db.scalars(
            select(CreatorRepresentation)
            .where(CreatorRepresentation.creator_id == priya.id)
            .order_by(CreatorRepresentation.created_at)
        )
    )
    assert [(r.representation_version, r.is_current) for r in rows] == [
        ("fake/v1", False),
        ("fake/v2", True),
    ]


def test_rebuild_skips_creators_already_at_this_version_unless_forced(db: Session) -> None:
    priya = profile(db, "priya", bio="Home cook", categories=[], languages=[], content_topics=[])
    db.commit()
    encoder = FakeEncoder()
    service = RepresentationService(db, encoder)

    service.rebuild(version="fake/v1")
    again = service.rebuild(version="fake/v1")
    assert again.unchanged == [priya.id] and again.built == []
    assert len(encoder.calls) == 1

    forced = service.rebuild(version="fake/v1", force=True)
    assert forced.built == [priya.id]
    assert len(encoder.calls) == 2
    assert current(db, priya.id).representation_version == "fake/v1"


def test_rebuild_accepts_seeded_format_shares_and_a_subset_of_creators(db: Session) -> None:
    seeded = profile(
        db,
        "seed",
        bio="Travel vlogs",
        categories=["travel"],
        languages=["en"],
        content_topics=[],
        content_formats={"REEL": 0.7, "YOUTUBE_LONG": 0.3},
    )
    other = profile(db, "other", bio="Tech", categories=[], languages=[], content_topics=[])
    db.commit()

    report = RepresentationService(db, FakeEncoder()).rebuild([seeded.id])

    assert report.built == [seeded.id]
    assert current(db, seeded.id).topic_metadata["content_formats"] == ["REEL", "YOUTUBE_LONG"]
    assert (
        db.scalar(
            select(CreatorRepresentation.id).where(CreatorRepresentation.creator_id == other.id)
        )
        is None
    )
