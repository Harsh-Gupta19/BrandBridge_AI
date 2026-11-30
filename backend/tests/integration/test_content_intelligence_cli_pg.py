"""scripts/content_intelligence.py end to end on PostgreSQL at 0015 (stub runtimes and encoder).

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

import os
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.orm import Session

from app.core import content_policy as policy
from app.models import CreatorContentItem, CreatorProfile, User
from app.models.enums import Platform
from app.models.social_account import SocialAccount
from app.services import content_models as cm
from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01
from scripts import content_intelligence as cli
from tests.support.content_worker_stubs import VERSIONS, StubRuntimes
from tests.support.migrate import upgrade_in_transaction
from tests.unit.test_content_intelligence_cli import StubEncoder, fake_registration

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
        schema = f"cli_{uuid4().hex}"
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


def creator_with_posts(db, captions, handle):
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(user)
    db.flush()
    profile = CreatorProfile(id=uuid4(), user_id=user.id, display_name=f"CLI {handle}")
    db.add(profile)
    db.flush()
    account = SocialAccount(id=uuid4(), profile_id=profile.id, profile_kind="CREATOR",
                            platform=Platform.INSTAGRAM, handle=handle,
                            external_account_id=uuid4().hex, data_provenance="CREATOR_PROVIDED")
    db.add(account)
    db.flush()
    db.add_all([CreatorContentItem(id=uuid4(), creator_id=profile.id, social_account_id=account.id,
                                   caption=c, data_provenance="CREATOR_PROVIDED") for c in captions])
    db.commit()
    return profile


def test_register_worker_refresh_clusters_and_prune_on_postgres(db, monkeypatch):
    monkeypatch.setattr(cm, "output01", lambda *a, **k: fake_registration(OUTPUT01))
    monkeypatch.setattr(cm, "auxiliary", lambda output, *a, **k: fake_registration(
        COMMERCIAL if output == "02" else LANGUAGE))
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(user)
    db.flush()
    profile = CreatorProfile(id=uuid4(), user_id=user.id, display_name="CLI Creator")
    db.add(profile)
    db.flush()
    account = SocialAccount(id=uuid4(), profile_id=profile.id, profile_kind="CREATOR",
                            platform=Platform.YOUTUBE, handle="cli",
                            external_account_id=uuid4().hex, data_provenance="CREATOR_PROVIDED")
    db.add(account)
    db.flush()
    items = [CreatorContentItem(id=uuid4(), creator_id=profile.id, social_account_id=account.id,
                                caption=c, data_provenance="CREATOR_PROVIDED")
             for c in ["Paneer tikka at home"] * 7 + ["Morning yoga flow"] * 4]
    db.add_all(items)
    db.commit()
    asked = []

    @contextmanager
    def session(isolation_level=None):
        yield db

    deps = cli.Deps(session=session, runtimes=StubRuntimes, encoder=StubEncoder,
                    env={k: "/staged" for k in ("OUTPUT01_BUNDLE_DIR", "OUTPUT01_ENCODER_DIR",
                                                "OUTPUT02_BUNDLE_DIR", "OUTPUT03_BUNDLE_DIR")},
                    input=lambda prompt: asked.append(prompt) or prompt.split("'")[1],
                    isatty=lambda: True, out=lambda text: None)

    models = cli.main(["register-models", "--trained-at-01", "2026-11-12"], deps)["models"]
    assert {m["result"] for m in models} == {"registered"}
    assert count(db, "model_versions", "status = 'candidate' AND NOT is_active") == 3
    assert {r for (r,) in db.execute(sa.text("SELECT model_version FROM model_versions"))} == (
        set(VERSIONS.values()))

    report = cli.main(["worker", "--store-vectors"], deps)
    assert report["counts"][OUTPUT01]["written"] == 11 and report["summaries"] == {"refreshed": 1}
    assert count(db, "content_item_embeddings", "embedding_role = 'query'") == 11
    ids = [m["id"] for m in models]
    assert cli.main(["refresh-summaries", "--all", "--model-ids", *ids], deps)["summaries"] == {
        "unchanged": 1}
    clusters = cli.main(["build-clusters", "--role", "passage", "--all", "--model-ids", *ids], deps)
    assert clusters["creators"] == {"rebuilt": 1} and clusters["clusters"] == 2
    assert count(db, "creator_content_clusters",
                 "is_current AND embedding_role = 'passage' AND creator_id = :c", c=profile.id) == 2

    # Edit two captions and rerun: the old rows become history, which prune can remove.
    for item in items[:2]:
        item.caption += " (edited)"
    db.commit()
    cli.main(["worker", "--store-vectors"], deps)
    history = count(db, "content_item_predictions", "NOT is_current")
    assert history == 6  # two posts x three outputs
    dry = cli.main(["prune", "--older-than", "0h"], deps)
    assert dry["applied"] is False
    assert dry["dry_run"]["content_item_predictions_output01"] == 2
    assert dry["dry_run"]["content_item_embeddings"] == 2
    applied = cli.main(["prune", "--older-than", "0h", "--apply"], deps)
    assert applied["applied"] is True and asked and "prune 8 rows" in asked[0]
    assert count(db, "content_item_predictions", "NOT is_current") == 0
    assert count(db, "content_item_predictions", "is_current") == 33


def test_connection_session_uses_read_committed(engine, monkeypatch):
    monkeypatch.setattr("app.core.config.get_settings",
                        lambda: SimpleNamespace(database_url=engine.url.render_as_string(
                            hide_password=False)))
    with cli.connection_session("READ COMMITTED") as session:
        assert session.scalar(sa.text("SHOW transaction_isolation")) == "read committed"
    with cli.connection_session("REPEATABLE READ") as session:
        assert session.scalar(sa.text("SHOW transaction_isolation")) == "repeatable read"


def test_trained_at_is_recorded_on_the_row(db, monkeypatch):
    when = datetime(2026, 11, 19, 19, 20, 59, tzinfo=UTC)
    reg = fake_registration(LANGUAGE)
    reg.fields["trained_at"] = when
    reg.fields["encoder_name"] = reg.fields["encoder_revision"] = None
    cm.ContentModelRegistry(db).register([reg])
    row = db.execute(sa.text("SELECT trained_at, encoder_name, metrics ->> 'validation_status' "
                             "FROM model_versions")).one()
    assert row == (when, None, "not_human_reviewed")
    assert policy.ENCODER_REVISION  # Output03 rows carry no encoder


def test_all_never_touches_an_unprocessed_creator_on_postgres(db, monkeypatch):
    monkeypatch.setattr(cm, "output01", lambda *a, **k: fake_registration(OUTPUT01))
    monkeypatch.setattr(cm, "auxiliary", lambda output, *a, **k: fake_registration(
        COMMERCIAL if output == "02" else LANGUAGE))
    done = creator_with_posts(db, ["Paneer tikka at home"] * 7 + ["Morning yoga flow"] * 4, "done")
    waiting = creator_with_posts(db, ["Paneer butter masala"] * 12, "waiting")

    @contextmanager
    def session(isolation_level=None):
        yield db

    deps = cli.Deps(session=session, runtimes=StubRuntimes, encoder=StubEncoder,
                    env={k: "/staged" for k in ("OUTPUT01_BUNDLE_DIR", "OUTPUT01_ENCODER_DIR",
                                                "OUTPUT02_BUNDLE_DIR", "OUTPUT03_BUNDLE_DIR")},
                    out=lambda text: None)
    ids = [m["id"] for m in cli.main(["register-models", "--trained-at-01", "2026-11-12"],
                                     deps)["models"]]
    cli.main(["worker", "--no-store-vectors", "--creator", str(done.id)], deps)
    db.execute(sa.text("UPDATE creator_profiles SET content_analysis = '{}'::jsonb WHERE id = :c"),
               {"c": done.id})
    db.commit()
    untouched = "content_analysis IS NULL OR NOT content_analysis ? 'output01'"

    dry = cli.main(["refresh-summaries", "--all", "--model-ids", *ids, "--dry-run"], deps)
    assert (dry["selected"], dry["would_write"]) == (1, 1)
    assert count(db, "creator_profiles", f"({untouched})") == 2  # dry run wrote nothing

    assert cli.main(["refresh-summaries", "--all", "--model-ids", *ids], deps)["summaries"] == {
        "refreshed": 1}
    clusters = cli.main(["build-clusters", "--role", "passage", "--all", "--model-ids", *ids],
                        deps)
    assert clusters["creators"] == {"rebuilt": 1}
    assert count(db, "creator_profiles", f"id = :c AND ({untouched})", c=waiting.id) == 1
    assert count(db, "creator_profiles", f"id = :c AND ({untouched})", c=done.id) == 0
    assert count(db, "creator_content_clusters", "creator_id = :c", c=waiting.id) == 0
    assert count(db, "content_item_predictions", "creator_id = :c", c=waiting.id) == 0
