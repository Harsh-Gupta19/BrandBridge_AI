"""Real disposable PostgreSQL Phase4 tests; no frozen data or models."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy.exc import DBAPIError
from test_output01_storage import db as shared_db
from test_output01_storage import seed, storage

from alembic import command
from app import research_migrations
from app.core.output01_inputs import source_input_hash
from app.database.base import Base
from app.ml.inference.output02_03_assets import version
from app.models.content_analysis import ContentProcessingJob, CreatorContentSnapshot
from app.models.creator_content_item import CreatorContentItem
from app.models.social_account import SocialAccount
from app.services.content_aggregate import ContentAggregateService
from app.services.content_pipeline import ContentPipelineService
from app.services.creator import CreatorForbiddenError
from app.services.output01_shadow import ScopePolicy

db = shared_db


def register_aux(service, reg):
    """Fixture registrations of the exact Output02/03 versions the summary reads."""
    for output, task in (("02", "output02_commercial_intent"), ("03", "output03_language")):
        service.register_model(
            reg.model_copy(
                update={
                    "model_version": version(output),
                    "task": task,
                    "output_schema_version": "output" + output + "_shadow_v1",
                    "unavailable_label_ids": [],
                }
            )
        )


def test_phase4_migration_empty_roundtrip_and_parity(db):
    _, c, cfg = db
    assert (
        compare_metadata(
            MigrationContext.configure(
                c, opts={"compare_type": True, "compare_server_default": True}
            ),
            Base.metadata,
        )
        == []
    )
    research_migrations.downgrade(c)
    command.downgrade(cfg, "0014_search_representations")
    assert "creator_content_snapshots" not in sa.inspect(c).get_table_names()
    command.upgrade(cfg, "head")
    assert (
        compare_metadata(
            MigrationContext.configure(
                c, opts={"compare_type": True, "compare_server_default": True}
            ),
            Base.metadata,
        )
        == []
    )


def test_snapshot_idempotency_stale_read_exclusion_and_immutability(db, monkeypatch):
    session, c, _ = db
    old, reg, user, creator, items = seed(db, count=2)
    records = []
    for i in items:
        item = session.get(CreatorContentItem, i)
        records.append(
            storage(reg, i).model_copy(
                update={"input_hash": source_input_hash(item.caption, item.metrics_json)}
            )
        )
    old.persist_batch(reg.model_version, records)
    register_aux(old, reg)
    policy = ScopePolicy(
        {"allowed_creator_ids": [str(creator)], "excluded_post_ids": [str(items[1])]}
    )
    service = ContentAggregateService(session, policy)
    result = service.refresh(creator)
    assert result["posts"] == 1 and result["inserted"]
    assert not service.refresh(creator)["inserted"]
    snapshot = session.scalar(sa.select(CreatorContentSnapshot))
    assert snapshot.summary["outputs"]["01"]["completed_posts"] == 1
    assert snapshot.summary["outputs"]["02"]["status_counts"] == {"pending": 1}
    assert snapshot.posts_analysed == 1 and snapshot.evidence_category_ids == ["food_and_cooking"]
    assert snapshot.sufficient_support is False and snapshot.data_provenance == "AI_DERIVED"
    assert len(snapshot.model_version_ids) == 3
    evidence = c.execute(
        sa.text(
            "SELECT posts_analysed, evidence_category_ids FROM creator_content_evidence_current "
            "WHERE creator_id=:c"
        ),
        {"c": creator},
    ).one()
    assert tuple(evidence) == (1, ["food_and_cooking"])
    monkeypatch.setenv("CONTENT_AGGREGATES_ENABLED", "true")
    out = service.read(NS(id=user), creator)
    assert out.status == "ready" and out.model_versions["01"] == reg.model_version
    assert out.posts_analysed == 1 and out.evidence_category_ids == ["food_and_cooking"]
    with pytest.raises(CreatorForbiddenError):
        service.read(NS(id=uuid4()), creator)
    session.get(CreatorContentItem, items[0]).caption = "An edited caption"
    session.commit()
    assert service.read(NS(id=user), creator).stale is True
    assert service.refresh(creator)["inserted"]
    assert service.read(NS(id=user), creator).summary["outputs"]["01"]["status_counts"] == {
        "pending": 1
    }
    with pytest.raises(DBAPIError):
        with c.begin_nested():
            c.execute(sa.text("UPDATE creator_content_snapshots SET policy_version='wrong'"))
    session.rollback()


def account(db, creator):
    session, _, _ = db
    row = SocialAccount(
        id=uuid4(),
        profile_id=creator,
        profile_kind="CREATOR",
        platform="YOUTUBE",
        external_account_id=str(uuid4()),
        verified_by_oauth=True,
        data_provenance="PUBLIC_OBSERVABLE",
    )
    session.add(row)
    session.commit()
    return row.id


def test_durable_job_new_generation_and_expired_lease(db):
    from app.repositories.content_analysis_repo import ContentAnalysisRepository

    session, _, _ = db
    _, _, _, creator, _ = seed(db, count=1)
    aid = account(db, creator)
    repo = ContentAnalysisRepository(session)
    repo.enqueue(aid)
    session.commit()
    job = repo.claim()
    token = job.lease_token
    jid = job.id
    session.commit()
    repo.enqueue(aid)
    session.commit()
    assert repo.finish(jid, token, 1, {"ok": True}) == 1
    session.commit()
    session.expire_all()
    job = session.get(ContentProcessingJob, jid)
    assert job.status == "pending" and job.requested_generation == 2
    assert repo.finish(jid, uuid4(), 2, {}) == 0
    job = repo.claim()
    session.commit()
    job.lease_until = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()
    job = repo.claim()
    assert job.attempts == 2
    assert job.lease_token != token


def test_pipeline_order_failure_is_durable_and_sync_can_retry(db, monkeypatch):
    from app.services import content_pipeline as module

    session, _, _ = db
    service, reg, _, creator, _ = seed(db, count=2)
    register_aux(service, reg)
    aid = account(db, creator)
    policy = ScopePolicy({"allowed_creator_ids": [str(creator)]})
    monkeypatch.setattr(module, "processing_policy", lambda db: policy)
    monkeypatch.setenv("CONTENT_PIPELINE_ENABLED", "true")
    monkeypatch.setenv("OUTPUT01_BUNDLE_DIR", "fixture")
    monkeypatch.setenv("OUTPUT02_BUNDLE_DIR", "fixture")
    monkeypatch.setenv("OUTPUT03_BUNDLE_DIR", "fixture")
    monkeypatch.setattr(module.AuxiliaryStorageService, "register", lambda *a: None)
    assert module.enqueue_after_sync(session, aid)["status"] == "queued"
    events = []

    def first(*args):
        events.append("01")
        return {"same_hash_skipped": 2}

    def rest(db, items, platforms, output, *args):
        events.append(output)
        return {"same_hash_skipped": 2}

    result = ContentPipelineService(session).process_next(
        classify_content=first, classify_other=rest
    )
    assert result["status"] == "completed" and events == ["01", "03", "02"], result
    assert ContentPipelineService(session).process_next()["status"] == "idle"
    module.enqueue_after_sync(session, aid)

    def fail(*a):
        raise ValueError("Fixture")

    assert ContentPipelineService(session).process_next(classify_content=fail)["status"] == "failed"
    session.expire_all()
    job = session.scalar(sa.select(ContentProcessingJob))
    assert job.status == "pending" and job.error_code == "ValueError"
    result = ContentPipelineService(session).process_next(
        classify_content=first, classify_other=rest
    )
    assert result["status"] == "completed"
