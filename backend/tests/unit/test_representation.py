"""Creator representations: cleaning, chunking, combining, and the service on SQLite.

pytest tests/unit/test_representation.py   (no model download: a fake encoder)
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
from app.ai.embeddings.encoder import EMBEDDING_DIMENSIONS, prefix_for
from app.database.base import Base
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.enums import DataProvenance
from app.models.user import User
from app.services.representation import (
    CHUNK_CHARS,
    MAX_CAPTIONS,
    PROFILE_WEIGHT,
    RepresentationService,
    build_source_text,
    caption_chunks,
    clean_text,
    combine,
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
    """Deterministic unit vectors: dimension 1 encodes the text length, so different texts
    give different (but reproducible) vectors."""

    name = "fake/test-encoder"
    dimensions = EMBEDDING_DIMENSIONS

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []

    def encode(
        self, texts: Sequence[str], *, kind: str = "passage", batch_size: int = 64
    ) -> list[list[float]]:
        self.calls.append((kind, list(texts)))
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


# ---- cleaning --------------------------------------------------------------------------------


def test_clean_text_drops_urls_mentions_and_emoji_but_keeps_hashtag_words() -> None:
    raw = "Dosa day! 🥞🔥 #millets #HealthyEating @priya_cooks https://t.co/abc www.x.in"
    assert clean_text(raw) == "Dosa day! millets HealthyEating"


def test_clean_text_keeps_every_script_and_plain_punctuation() -> None:
    assert clean_text("आज का नाश्ता: मिलेट डोसा 😋 #healthy") == "आज का नाश्ता: मिलेट डोसा healthy"
    assert clean_text("Price ₹499 (50% off) - today only!") == "Price ₹499 (50% off) - today only!"
    assert clean_text("ਸਤ ਸ੍ਰੀ ਅਕਾਲ 🙏 | தமிழ் | বাংলা") == "ਸਤ ਸ੍ਰੀ ਅਕਾਲ தமிழ் বাংলা"
    # A zero-width joiner inside a conjunct is removed without splitting the word.
    assert clean_text("क्‍ष और ❤️") == "क्ष और"


def test_clean_text_collapses_whitespace_and_handles_none() -> None:
    assert clean_text("  a \n\n  b\t c  ") == "a b c"
    assert clean_text(None) == ""
    assert clean_text("🥞🔥🙏") == ""


# ---- source text: profile passage + caption chunks ---------------------------------------------


def test_profile_passage_is_in_a_fixed_order_without_language_codes() -> None:
    row = CreatorProfile(
        display_name="Priya",
        headline="Millet recipes 🌾",
        bio="  Home cook from Pune.  ",
        categories=["food", "nutrition"],
        content_topics=[],
        languages=["en", "hi"],
        content_formats={"REEL": 0.6},
    )
    prefs = CreatorPreference(values_statement="No miracle claims.")
    source = build_source_text(row, prefs, ["Dosa day! #millets", "", "  "])
    assert (
        source.profile
        == "Millet recipes \nHome cook from Pune. \nfood nutrition \nNo miracle claims."
    )
    assert source.chunks == ["Dosa day! millets"]
    assert source.text == (
        "Millet recipes \nHome cook from Pune. \nfood nutrition \nNo miracle claims."
        "\n===\nDosa day! millets"
    )


def test_captions_are_packed_into_chunks_under_the_size_limit() -> None:
    captions = [f"caption number {i} " + "x" * 150 for i in range(40)]
    chunks = caption_chunks(captions)
    assert len(chunks) > 1
    assert all(len(c) <= CHUNK_CHARS for c in chunks)
    assert chunks[0].startswith("caption number 0 ")
    # Nothing lost, nothing duplicated, newest first.
    joined = " ".join(chunks)
    assert all(f"caption number {i} " in joined for i in range(40))


def test_captions_are_trimmed_and_capped_at_max_captions() -> None:
    captions = ["a" * 500] + [f"post {i}" for i in range(100)]
    chunks = caption_chunks(captions)
    joined = " ".join(chunks)
    assert joined.startswith("a" * 280 + " post 0")
    assert f"post {MAX_CAPTIONS - 2}" in joined and f"post {MAX_CAPTIONS - 1}" not in joined
    assert MAX_CAPTIONS == 60


def test_empty_profile_and_captions_give_empty_source() -> None:
    row = CreatorProfile(display_name="x", categories=[], content_topics=[], languages=[])
    assert build_source_text(row, None, ["🥞", ""]).is_empty


# ---- combining ---------------------------------------------------------------------------------


def unit(*coords: float) -> list[float]:
    v = list(coords) + [0.0] * (EMBEDDING_DIMENSIONS - len(coords))
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def test_combine_weights_profile_and_mean_of_chunks_and_normalises() -> None:
    profile_vec = unit(1, 0)
    chunks = [unit(0, 1), unit(0, 1)]
    out = combine(profile_vec, chunks)
    assert out[0] == pytest.approx(PROFILE_WEIGHT / math.sqrt(2 * PROFILE_WEIGHT**2))
    assert out[1] == pytest.approx(out[0])
    assert math.sqrt(sum(x * x for x in out)) == pytest.approx(1.0)


def test_combine_with_only_one_side_returns_that_side() -> None:
    assert combine(unit(1, 0), []) == pytest.approx(unit(1, 0))
    assert combine(None, [unit(0, 1), unit(0, 1)]) == pytest.approx(unit(0, 1))
    with pytest.raises(ValueError):
        combine(None, [])


# ---- versions and prefixes -------------------------------------------------------------------


def test_representation_version_names_model_and_recipe_without_a_date() -> None:
    assert (
        representation_version("intfloat/multilingual-e5-small") == "multilingual-e5-small/src-v2"
    )
    assert len(representation_version("org/" + "m" * 60)) <= 32


def test_e5_models_get_instruction_prefixes_and_others_do_not() -> None:
    assert prefix_for("intfloat/multilingual-e5-small", "passage") == "passage: "
    assert prefix_for("intfloat/multilingual-e5-small", "query") == "query: "
    assert prefix_for("BAAI/bge-small-en-v1.5", "passage") == ""
    assert prefix_for("BAAI/bge-m3", "query") == ""


# ---- service -----------------------------------------------------------------------------------


def current(db: Session, creator_id) -> CreatorRepresentation:
    return db.execute(
        select(CreatorRepresentation).where(
            CreatorRepresentation.creator_id == creator_id,
            CreatorRepresentation.is_current.is_(True),
        )
    ).scalar_one()


def add_posts(
    db: Session, creator: CreatorProfile, captions: list[str], audio_language: str | None = None
) -> None:
    for i, caption in enumerate(captions):
        db.add(
            CreatorContentItem(
                creator_id=creator.id,
                external_content_id=f"{creator.display_name}-{i}",
                caption=caption,
                metrics_json={"default_audio_language": audio_language} if audio_language else {},
                data_provenance=DataProvenance.PUBLIC_OBSERVABLE,
                published_at=datetime.now(UTC) - timedelta(days=i),
            )
        )


def test_rebuild_encodes_profile_and_chunks_as_passages_and_writes_one_current_row(
    db: Session,
) -> None:
    priya = profile(
        db,
        "priya",
        bio="Home cook",
        categories=["food"],
        languages=["en"],
        content_topics=["millets"],
    )
    add_posts(db, priya, ["caption 0 #dosa", "caption 1 🥞", "आज का डोसा"], audio_language="hi")
    empty = profile(db, "blank", categories=[], languages=[], content_topics=[])
    add_posts(db, empty, ["🙏"])
    db.commit()
    encoder = FakeEncoder()

    report = RepresentationService(db, encoder).rebuild()

    assert report.built == [priya.id]
    assert report.skipped_empty == [empty.id]
    assert report.passages == 2  # the profile passage + one caption chunk
    row = current(db, priya.id)
    assert row.encoder_name == "fake/test-encoder"
    assert row.representation_version == report.version == "test-encoder/src-v2"
    assert row.source_text == "Home cook \nfood \nmillets\n===\ncaption 0 dosa caption 1 आज का डोसा"
    assert len(row.overall_embedding) == EMBEDDING_DIMENSIONS
    assert row.topic_metadata["categories"] == ["food"]
    assert row.topic_metadata["caption_chunks"] == 1
    assert row.topic_metadata["profile_weight"] == PROFILE_WEIGHT
    # The language profile: spoken from the platform's tag, written from the captions.
    assert row.topic_metadata["spoken_languages"] == {"hi": 1.0}
    assert row.topic_metadata["caption_languages"] == {"en": 0.667, "hi": 0.333}
    assert row.topic_metadata["dominant_language"] == "hi"
    assert row.topic_metadata["language_posts"] == 3
    assert encoder.calls == [
        ("passage", ["Home cook \nfood \nmillets", "caption 0 dosa caption 1 आज का डोसा"])
    ]


def test_rebuild_works_with_captions_only_or_profile_only(db: Session) -> None:
    quiet = profile(db, "quiet", categories=[], languages=[], content_topics=[])
    add_posts(db, quiet, ["only posts, no bio"])
    bio_only = profile(db, "bio", bio="Only a bio", categories=[], languages=[], content_topics=[])
    db.commit()

    report = RepresentationService(db, FakeEncoder()).rebuild()

    assert set(report.built) == {quiet.id, bio_only.id}
    assert current(db, quiet.id).topic_metadata["profile_weight"] is None
    assert current(db, quiet.id).source_text == "\n===\nonly posts, no bio"
    assert current(db, bio_only.id).source_text == "Only a bio\n===\n"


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


def test_rebuild_skips_creators_already_at_this_version_unless_forced_or_changed(
    db: Session,
) -> None:
    priya = profile(db, "priya", bio="Home cook", categories=[], languages=[], content_topics=[])
    db.commit()
    encoder = FakeEncoder()
    service = RepresentationService(db, encoder)

    service.rebuild()
    again = service.rebuild()
    assert again.unchanged == [priya.id] and again.built == []
    assert len(encoder.calls) == 1

    priya.bio = "Home cook, now vegan"  # same version, new text: re-embedded
    db.commit()
    changed = service.rebuild()
    assert changed.built == [priya.id]

    forced = service.rebuild(force=True)
    assert forced.built == [priya.id]
    assert len(encoder.calls) == 3


def test_rebuild_refreshes_a_stale_language_profile_without_re_encoding(db: Session) -> None:
    priya = profile(db, "priya", bio="Home cook", categories=[], languages=[], content_topics=[])
    add_posts(db, priya, ["Bahut tasty tha yaar"], audio_language="hi")
    db.commit()
    encoder = FakeEncoder()
    service = RepresentationService(db, encoder)
    service.rebuild()

    # Pretend the row was written before language profiles existed.
    row = current(db, priya.id)
    row.topic_metadata = {k: v for k, v in row.topic_metadata.items() if "language" not in k}
    db.commit()
    assert "dominant_language" not in current(db, priya.id).topic_metadata

    report = service.rebuild()

    assert report.refreshed == [priya.id] and report.built == [] and report.unchanged == []
    assert len(encoder.calls) == 1  # no second encoder call
    refreshed = current(db, priya.id)
    assert refreshed.id == row.id  # same row, same vector
    assert refreshed.topic_metadata["dominant_language"] == "hi"
    assert refreshed.topic_metadata["caption_languages"] == {"hi-Latn": 1.0}
    assert service.rebuild().unchanged == [priya.id]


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
