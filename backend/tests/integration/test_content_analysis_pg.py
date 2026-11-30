"""Content-analysis endpoint and review CSV loop on PostgreSQL at 0015 (stub runtimes).

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

import csv
import os
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.v1.endpoints import creators as endpoints
from app.core import content_policy as policy
from app.database.session import get_db
from app.models import CreatorContentItem, CreatorProfile, ModelVersion, User
from app.models.enums import Platform, UserRole
from app.models.social_account import SocialAccount
from app.models.user_role import UserRoleRow
from app.services.content_review import ContentReviewService
from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01, ContentWorker
from app.services.creator_content_analysis import CreatorContentAnalysisService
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
        schema = f"ca_{uuid4().hex}"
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


def person(db, role):
    row = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x",
               roles=[UserRoleRow(role=role)])
    db.add(row)
    db.flush()
    return row


def setup(db):
    models = {t: ModelVersion(
        id=uuid4(), model_version=VERSIONS[t], algorithm="stub",
        feature_version="output01_preprocess_v1", trained_at=datetime.now(UTC), task=TASKS[t],
        status="candidate", taxonomy_version="1.1-draft", encoder_name=policy.ENCODER_NAME,
        encoder_revision=policy.ENCODER_REVISION) for t in (OUTPUT01, COMMERCIAL, LANGUAGE)}
    db.add_all(models.values())
    owner = person(db, UserRole.CREATOR)
    profile = CreatorProfile(id=uuid4(), user_id=owner.id, display_name="PG Creator")
    db.add(profile)
    db.flush()
    account = SocialAccount(id=uuid4(), profile_id=profile.id, profile_kind="CREATOR",
                            platform=Platform.INSTAGRAM, handle="pg",
                            external_account_id=uuid4().hex, data_provenance="CREATOR_PROVIDED")
    db.add(account)
    db.flush()
    items = [CreatorContentItem(id=uuid4(), creator_id=profile.id, social_account_id=account.id,
                                caption=c, data_provenance="CREATOR_PROVIDED")
             for c in ["Paneer tikka at home"] * 3 + ["Morning yoga flow"]]
    db.add_all(items)
    db.commit()
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    return models, owner, profile, items


def get(db, path, signed_in=None):
    api = FastAPI()
    api.include_router(endpoints.router)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[endpoints.get_content_analysis_service] = (
        lambda: CreatorContentAnalysisService(db, SimpleNamespace(content_analysis_enabled=True)))
    if signed_in is not None:
        api.dependency_overrides[get_current_user] = lambda: signed_in
    return TestClient(api).get(path)


def test_endpoint_owner_other_user_signed_out_and_stale(db, tmp_path):
    models, owner, profile, items = setup(db)
    path = f"/creators/{profile.id}/content-analysis"
    body = get(db, path, owner).json()
    assert body["status"] == "ready" and body["usable_for_matching"] is False
    assert {m["status"] for m in body["models"]} == {"candidate"}
    assert body["summary"]["category_shares"] == {"food_and_cooking": 0.75,
                                                  "health_and_wellness": 0.25}
    assert get(db, path, person(db, UserRole.CREATOR)).status_code == 403
    assert get(db, path).status_code == 401

    # Review round trip on PostgreSQL: the correction makes the summary stale until refreshed.
    reviewer = person(db, UserRole.CREATOR)
    db.commit()
    service = ContentReviewService(db, root=tmp_path)
    export = tmp_path / "pg.csv"
    assert service.export(models[OUTPUT01].id, export, below=0.95)["rows"] == 4
    with export.open(newline="", encoding="utf-8") as handle:
        exported = list(csv.DictReader(handle))
    exported[0]["correction_category"] = "travel"
    with export.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(exported[0]))
        writer.writeheader()
        writer.writerows(exported)
    result = service.import_corrections(export, reviewer.id)
    assert result["labels_written"] == 1 and result["refused"] == []
    assert db.scalar(sa.text(
        "SELECT count(*) FROM content_item_human_labels WHERE source = 'REVIEWER' "
        "AND labelled_by = :r AND is_current"), {"r": reviewer.id}) == 1
    assert get(db, path, owner).json()["status"] == "stale"


def test_edited_caption_and_new_post_are_stale_on_postgres(db):
    models, owner, profile, items = setup(db)
    path = f"/creators/{profile.id}/content-analysis"
    items[0].caption = "Paneer tikka, edited"
    db.commit()
    assert get(db, path, owner).json()["stale_reasons"] == ["waiting_for_reprocessing"]
    db.add(CreatorContentItem(id=uuid4(), creator_id=profile.id,
                              social_account_id=items[0].social_account_id,
                              caption="A brand new post", data_provenance="CREATOR_PROVIDED"))
    db.commit()
    assert get(db, path, owner).json()["stale_reasons"] == ["new_posts",
                                                            "waiting_for_reprocessing"]
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    body = get(db, path, owner).json()
    assert body["status"] == "ready" and body["stale_reasons"] == []
    assert body["summary"]["posts"]["total"] == 5
