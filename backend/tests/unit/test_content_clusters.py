"""Content clusters on SQLite with a fake encoder: k by post count, grouping, deterministic
labels, the rows under the current representation, topics filled only when empty, and the
evaluation helpers.

    pytest tests/unit/test_content_clusters.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database.base import Base
from app.models.creator_content_cluster import CreatorContentCluster
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.enums import DataProvenance, InitiatedBy, Platform
from app.models.social_account import SocialAccount
from app.models.user import User
from app.services.content_analysis import ContentSample
from app.services.content_clusters import (
    ClusterBuilder,
    ClusterRow,
    assign_clusters,
    choose_k,
    derive_topics,
    label_group,
    score_sets,
    truth_from_captions,
)

TABLES = {
    "users", "creator_profiles", "social_accounts", "creator_content_items",
    "creator_representations", "creator_content_clusters",
}  # fmt: skip
FOOD = ["ragi dosa recipe for breakfast", "millet khichdi cooking tonight", "baking a snack",
        "street food dinner with chef friends", "easy recipes for lunch", "kitchen dessert idea",
        "tasty biryani cooking", "idli recipe millet batter", "meal prep snacks"]  # fmt: skip
FITNESS = ["gym workout and cardio", "yoga and strength training", "running hiit session",
           "muscle building lifting", "pilates morning exercise", "workouts for athletes",
           "crossfit training day", "fitness cardio routine"]  # fmt: skip


class FakeEncoder:
    """Food captions land near e1, fitness captions near e2, so k-means has two clear groups."""

    name = "fake-e5"
    dimensions = 384

    def encode(self, texts, *, kind="passage", batch_size=64):
        out = []
        for i, text in enumerate(texts):
            base = np.zeros(384, dtype=np.float32)
            base[0 if any(w in text for w in ("recipe", "cook", "food", "snack", "meal", "dosa", "idli", "biryani", "dessert", "kitchen")) else 1] = 1.0  # fmt: skip
            base[2 + (i % 5)] = 0.1
            out.append((base / np.linalg.norm(base)).tolist())
        return out


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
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
    yield sessionmaker(autocommit=False, autoflush=False, bind=engine)
    engine.dispose()


def _creator(db, name, *, topics=None, captions=FOOD + FITNESS):
    user = User(email=f"{name.lower()}@example.com", hashed_password="x", is_active=True, status="ACTIVE")  # fmt: skip
    db.add(user)
    db.flush()
    profile = CreatorProfile(user_id=user.id, display_name=name, country_code="IN", languages=["hi"],
                             categories=["food"], content_topics=topics or [], is_discoverable=True,
                             status="PUBLISHED", completeness_score=Decimal("0.9"))  # fmt: skip
    db.add(profile)
    db.flush()
    account = SocialAccount(profile_id=profile.id, profile_kind=InitiatedBy.CREATOR, platform=Platform.INSTAGRAM,
                            external_account_id=f"ig-{name}", handle=name, verified_by_oauth=True,
                            data_provenance=DataProvenance.AUTHORIZED_API)  # fmt: skip
    db.add(account)
    db.flush()
    for i, caption in enumerate(captions):
        db.add(CreatorContentItem(creator_id=profile.id, social_account_id=account.id, caption=caption,
                                  published_at=datetime.now(UTC) - timedelta(days=i),
                                  metrics_json={"hashtags": ["#millets"] if "millet" in caption else []},
                                  data_provenance=DataProvenance.AUTHORIZED_API))  # fmt: skip
    db.add(CreatorRepresentation(creator_id=profile.id, representation_version="fake/src-v2", encoder_name="fake",
                                 source_text="x", overall_embedding=[1.0] + [0.0] * 383, is_current=True))  # fmt: skip
    db.flush()
    return profile


def test_pure_parts():
    assert choose_k(3) == 1 and choose_k(8) == 2 and choose_k(60) == 4 and choose_k(500) == 6
    vectors = np.array([[1, 0], [1, 0.01], [0, 1], [0.01, 1]], dtype=np.float32)
    groups = assign_clusters(vectors, 2)
    assert groups[0] == groups[1] and groups[2] == groups[3] and groups[0] != groups[2]
    assert list(assign_clusters(vectors, 1)) == [0, 0, 0, 0]

    food = [ContentSample("INSTAGRAM", "REEL", text=t, hashtags=("#millets",)) for t in FOOD]
    label, kind, tags = label_group(food, 0)
    assert label == "food" and kind == "category" and tags == ["millets"]
    vague = [ContentSample("INSTAGRAM", "REEL", text="hello there", hashtags=("#Pune", "#pune"))]
    assert label_group(vague, 1) == ("pune", "hashtag", ["pune"])
    assert label_group([ContentSample("INSTAGRAM", "REEL", text="hello there")], 2)[0] == "topic-3"

    rows = [ClusterRow("fitness", 0.4, [], 4, ["gym"]), ClusterRow("food", 0.6, [], 6, ["millets", "food"])]
    assert derive_topics(rows) == ["food", "millets", "fitness", "gym"]

    truth = truth_from_captions([{"content_categories": ["food"]}] * 9 + [{"content_categories": ["travel"]}])
    assert truth == {"food", "travel"}
    assert truth_from_captions([{"content_categories": ["food"]}] * 19 + [{"content_categories": ["travel"]}]) == {"food"}  # fmt: skip
    assert score_sets({"food", "beauty"}, {"food", "travel"}) == {"precision": 0.5, "recall": 0.5, "f1": 0.5}
    assert score_sets(set(), {"food"})["f1"] == 0.0


def test_builder_writes_clusters_and_fills_empty_topics_only(session_factory):
    with session_factory() as db:
        priya = _creator(db, "Priya")
        rohan = _creator(db, "Rohan", topics=["my own topic"])
        nobody = _creator(db, "Nobody", captions=[])
        db.commit()
        ids = {"priya": priya.id, "rohan": rohan.id, "nobody": nobody.id}

    with session_factory() as db:
        builder = ClusterBuilder(db, FakeEncoder())
        report = builder.build_for_creator(ids["priya"])
        assert report.skipped is None and report.posts == 17 and len(report.clusters) == 2
        labels = {c.label: c for c in report.clusters}
        assert set(labels) == {"food", "fitness"}
        assert labels["food"].item_count == 9 and labels["fitness"].item_count == 8
        assert abs(labels["food"].share - 9 / 17) < 1e-3 and labels["food"].kind == "category"
        assert report.topics[:2] == ["food", "millets"] and report.topics_written is True

        rows = db.execute(select(CreatorContentCluster)).scalars().all()
        assert len(rows) == 2 and {r.label for r in rows} == {"food", "fitness"}
        profile = db.get(CreatorProfile, ids["priya"])
        assert profile.content_topics[:2] == ["food", "millets"]
        representation = db.execute(select(CreatorRepresentation).where(CreatorRepresentation.creator_id == ids["priya"])).scalar_one()  # fmt: skip
        meta = representation.topic_metadata["clusters"]
        assert meta["version"] == "clusters-v1" and meta["posts"] == 17 and len(meta["labels"]) == 2

        # Rebuilding replaces the rows rather than piling up.
        builder.build_for_creator(ids["priya"])
        assert len(db.execute(select(CreatorContentCluster)).scalars().all()) == 2

        # A creator who typed topics keeps them; one without captions is skipped.
        kept = builder.build_for_creator(ids["rohan"])
        assert kept.topics_written is False
        assert db.get(CreatorProfile, ids["rohan"]).content_topics == ["my own topic"]
        assert builder.build_for_creator(ids["nobody"]).skipped == "no captions"

        summary = builder.rebuild([ids["priya"], ids["rohan"], ids["nobody"]])
        assert summary["built"] == 2 and summary["skipped"] == 1 and summary["creators"] == 3
