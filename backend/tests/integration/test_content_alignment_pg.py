"""HY best_post on PostgreSQL: the pgvector query equals the Python path on the same rows.

Set TEST_DATABASE_URL to run; the test migrates its own schema and rolls back.
"""

import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.orm import Session

from app.core import content_policy as policy
from app.models import CreatorContentItem, CreatorProfile, ModelVersion, User
from app.models.content_intelligence import ContentItemEmbedding, ContentItemPrediction
from app.models.enums import Platform
from app.models.social_account import SocialAccount
from app.repositories.content_alignment_repo import ContentAlignmentRepository
from app.services import content_alignment as ca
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
        schema = f"hy_{uuid4().hex}"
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


def _model(db, name, task):
    row = ModelVersion(id=uuid4(), model_version=name, algorithm="stub", feature_version="x",
                       trained_at=datetime.now(UTC), task=task, status="candidate",
                       encoder_name=policy.ENCODER_NAME, encoder_revision=policy.ENCODER_REVISION)
    db.add(row)
    db.flush()
    return row


def _creator(db, n):
    owner = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(owner)
    db.flush()
    profile = CreatorProfile(id=uuid4(), user_id=owner.id, display_name="Stub")
    db.add(profile)
    db.flush()
    account = SocialAccount(id=uuid4(), profile_id=profile.id, profile_kind="CREATOR",
                            platform=Platform.INSTAGRAM, handle="stub",
                            external_account_id=uuid4().hex, data_provenance="CREATOR_PROVIDED")
    db.add(account)
    db.flush()
    items = [CreatorContentItem(id=uuid4(), creator_id=profile.id, social_account_id=account.id,
                                caption=f"post {i}", data_provenance="CREATOR_PROVIDED")
             for i in range(n)]
    db.add_all(items)
    db.flush()
    return profile, items


def test_sql_best_post_equals_the_python_path(db):
    o1 = _model(db, ca.HY_MODELS["OUTPUT01"], "output01_caption")
    old = _model(db, "old-output01", "output01_caption")  # a second version holding the same vectors
    rng = np.random.default_rng(13)
    creators = []
    for n in (2, 3, 6, 9):
        profile, items = _creator(db, n)
        creators.append(profile.id)
        for i, item in enumerate(items):
            status = "GATED" if i == n - 1 and n > 3 else "COMPLETED"
            db.add(ContentItemPrediction(
                id=uuid4(), content_item_id=item.id, creator_id=profile.id, model_version_id=o1.id,
                output_type="OUTPUT01", status=status, input_hash="h",
                label="unclear" if status == "GATED" else "food_and_cooking", result={}))
            vector = rng.normal(size=384).astype(np.float32).tolist()
            for model in (o1, old):  # duplicates per post must count once
                db.add(ContentItemEmbedding(id=uuid4(), content_item_id=item.id,
                                            creator_id=profile.id, model_version_id=model.id,
                                            embedding_role="query", input_hash="h", embedding=vector))
    db.flush()
    repo = ContentAlignmentRepository(db)
    requirement = rng.normal(size=384).tolist()
    sql = repo.best_post_raw(creators, requirement, o1.id)
    python = repo._best_post_python(creators, np.asarray(requirement), o1.id,
                                    {c: None for c in creators})
    assert sql[creators[0]] is None and python[creators[0]] is None  # 2 posts
    for c in creators[1:]:
        assert sql[c] == pytest.approx(python[c], abs=1e-6)
