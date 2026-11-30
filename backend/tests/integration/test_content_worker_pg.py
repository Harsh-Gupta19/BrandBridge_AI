"""Content worker on PostgreSQL + pgvector at 0015, with the stub runtimes (no bundles).

Real partial unique indexes, JSONB, vectors, history trigger and the shared worker advisory lock.
Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.orm import Session

from app.core import content_policy as policy
from app.models import CreatorContentItem, CreatorProfile, ModelVersion, User
from app.models.enums import Platform
from app.models.social_account import SocialAccount
from app.repositories.content_intelligence_repo import WORKER_LOCK_KEY
from app.services.content_signals import ContentSignalsService
from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01, ContentWorker
from tests.support.content_worker_stubs import TASKS, VERSIONS, StubRuntimes
from tests.support.migrate import upgrade_in_transaction

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL migration tests")
    engine = sa.create_engine(url)
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"))
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine):
    with engine.connect() as connection:
        transaction = connection.begin()
        schema = f"cw_{uuid4().hex}"
        default_schema = connection.dialect.default_schema_name
        connection.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(sa.text(f'SET LOCAL search_path TO "{schema}", public'))
        connection.dialect.default_schema_name = schema
        cfg = Config()
        cfg.set_main_option("script_location", str(BACKEND / "alembic"))
        cfg.attributes["connection"] = connection
        upgrade_in_transaction(cfg)
        with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
            try:
                yield session
            finally:
                transaction.rollback()
                connection.dialect.default_schema_name = default_schema


def count(db, table, where="true", **params):
    return db.scalar(sa.text(f"SELECT count(*) FROM {table} WHERE {where}"), params)


def shared_locks(db):
    return db.scalar(sa.text(
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND mode = 'ShareLock' "
        "AND objid = :k AND pid = pg_backend_pid()"), {"k": WORKER_LOCK_KEY})


def setup(db, captions_by_creator):
    models = {}
    for t in (OUTPUT01, COMMERCIAL, LANGUAGE):
        models[t] = ModelVersion(
            id=uuid4(), model_version=VERSIONS[t], algorithm="stub",
            feature_version="output01_preprocess_v1", trained_at=datetime.now(UTC), task=TASKS[t],
            status="candidate", taxonomy_version="1.1-draft", encoder_name=policy.ENCODER_NAME,
            encoder_revision=policy.ENCODER_REVISION,
            metrics={"validation_status": "not_human_reviewed"})
    db.add_all(models.values())
    creators = []
    for captions in captions_by_creator:
        user = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
        profile = CreatorProfile(id=uuid4(), user_id=user.id, display_name="Worker Test")
        db.add_all([user, profile])
        db.flush()
        account = SocialAccount(id=uuid4(), profile_id=profile.id, profile_kind="CREATOR",
                                platform=Platform.YOUTUBE, handle="w",
                                external_account_id=uuid4().hex,
                                data_provenance="CREATOR_PROVIDED")
        db.add(account)
        db.flush()
        items = [CreatorContentItem(id=uuid4(), creator_id=profile.id,
                                    social_account_id=account.id, caption=c,
                                    data_provenance="CREATOR_PROVIDED") for c in captions]
        db.add_all(items)
        creators.append((profile, items))
    db.commit()
    return models, creators


def test_worker_run_rerun_edit_and_creator_delete_on_postgres(db):
    models, creators = setup(db, [
        ["Paneer tikka at home"] * 4 + ["Morning yoga flow"] * 2 + ["GATE", "FAIL sponsored"],
        ["Morning yoga flow"] * 3,
    ])
    ids = [m.id for m in models.values()]
    seen_locks = []

    def signals(session):
        seen_locks.append(shared_locks(session))
        return ContentSignalsService(session, model_ids=ids)

    report = ContentWorker(db, StubRuntimes(), store_vectors=True, signals=signals,
                           batch_size=3).run()
    assert report["creators"] == 2 and seen_locks == [1, 1] and shared_locks(db) == 0
    assert count(db, "content_item_predictions", "output_type = 'OUTPUT01'") == 11
    assert count(db, "content_item_predictions", "status = 'FAILED'") == 2
    assert count(db, "content_item_predictions",
                 "output_type = 'OUTPUT01' AND status = 'GATED' AND label = 'unclear'") == 1
    # Every Output02 row points at the Output01 row of the same post and caption revision.
    assert count(db, "content_item_predictions c JOIN content_item_predictions o "
                     "ON o.id = c.dependency_prediction_id",
                 "c.output_type = 'COMMERCIAL_INTENT' AND o.content_item_id = c.content_item_id "
                 "AND o.input_hash = c.input_hash") == 10
    assert count(db, "content_item_embeddings", "embedding_role = 'query'") == 9
    first = creators[0][0]
    db.refresh(first)
    summary = first.content_analysis["output01"]
    assert summary["category_shares"] == {"food_and_cooking": round(4 / 6, 4),
                                          "health_and_wellness": round(2 / 6, 4)}

    rows_before = count(db, "content_item_predictions")
    rt = StubRuntimes()
    assert ContentWorker(db, rt, store_vectors=True, signals=signals).run()["summaries"] == {
        "unchanged": 2}
    assert rt.loaded == {} and count(db, "content_item_predictions") == rows_before

    edited = creators[1][1][0]
    edited.caption = "Paneer tikka, sponsored"
    db.commit()
    rt = StubRuntimes()
    ContentWorker(db, rt, store_vectors=True, signals=signals).run()
    assert [r["content_item_id"] for r in rt.o1.calls[0]] == [str(edited.id)]
    assert count(db, "content_item_predictions", "content_item_id = :i AND NOT is_current",
                 i=edited.id) == 3
    assert db.scalar(sa.text(
        "SELECT label FROM content_item_predictions WHERE content_item_id = :i "
        "AND output_type = 'COMMERCIAL_INTENT' AND is_current"), {"i": edited.id}) == (
        "brand_sponsored")

    db.execute(sa.text("DELETE FROM creator_profiles WHERE id = :c"), {"c": first.id})
    for table in ("content_item_predictions", "content_item_embeddings"):
        assert count(db, table, "creator_id = :c", c=first.id) == 0, table
    assert count(db, "content_item_predictions", "creator_id = :c", c=creators[1][0].id) > 0
