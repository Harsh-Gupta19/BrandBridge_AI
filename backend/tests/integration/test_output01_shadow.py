"""Disposable PostgreSQL shadow/revision integration tests; synthetic fixtures only."""

import csv
from types import SimpleNamespace
from uuid import uuid4

import pytest
import sqlalchemy as sa

from app.core.output01_inputs import prepare_input
from app.core.output01_shadow_config import guard_database
from app.models.creator_content_item import CreatorContentItem
from app.models.output01_storage import ContentItemPrediction, MLModelVersion
from app.services.output01_shadow import ScopePolicy, after_sync, classify_batch
from tests.integration import test_output01_storage as fixtures


@pytest.fixture
def db(request):
    return request.getfixturevalue("storage_db")


storage_db = fixtures.db
seed = fixtures.seed
storage = fixtures.storage


def policy(creator):
    return ScopePolicy({"allowed_creator_ids": [str(creator)], "excluded_post_ids": []})


class FixtureRuntime:
    def __init__(self, reg):
        self.reg = reg
        self.encoder = SimpleNamespace(vectors={})
        self.calls = 0

    def predict_batch(self, records):
        self.calls += 1
        rows = []
        for i, r in enumerate(records):
            s = storage(
                self.reg,
                r["content_item_id"],
                index=i,
                status="gated"
                if r["caption"] == "12345"
                else "failed"
                if r["caption"] is None
                else "completed",
            )
            pre = prepare_input(r["caption"], {"hashtags": r.get("stored_hashtags")})
            if s.prediction.status == "completed":
                import numpy as np

                self.encoder.vectors[pre["model_text_hash"]] = np.asarray(
                    s.embedding, dtype=np.float32
                )
            rows.append(s.prediction)
        return rows


def test_hook_off_no_calls_and_hosted_url_rejected(monkeypatch):
    monkeypatch.delenv("OUTPUT01_SHADOW_ENABLED", raising=False)
    assert after_sync(None, [])["status"] == "disabled"
    for url in (
        "postgresql+psycopg://x:y@db.supabase.co/x",
        "postgresql+psycopg://x:y@localhost:5435/brandbridge",
    ):
        with pytest.raises(ValueError):
            guard_database(url)


def test_shadow_all_statuses_idempotency_exclusion_and_changed_input(db):
    service, reg, _, creator, ids = seed(db, 4)
    session = db[0]
    items = [session.get(CreatorContentItem, i) for i in ids]
    items[1].caption = "12345"
    items[2].caption = None
    excluded = items[3]
    excluded.metrics_json = {"output01_shadow_role": "test"}
    session.commit()
    rt = FixtureRuntime(reg)
    p = policy(creator)
    platforms = dict.fromkeys(ids, "INSTAGRAM")
    result = classify_batch(
        session, items, platforms, reg.model_version, p, runtime_factory=lambda: rt
    )
    assert (result["completed"], result["gated"], result["failed"], result["scope_excluded"]) == (
        1,
        1,
        1,
        1,
    )
    assert rt.calls == 1
    again = classify_batch(
        session, items, platforms, reg.model_version, p, runtime_factory=lambda: rt
    )
    assert again["processed"] == 0 and rt.calls == 1
    items[0].caption = "Updated meaningful cooking caption"
    session.commit()
    assert (
        classify_batch(
            session, items[:1], platforms, reg.model_version, p, runtime_factory=lambda: rt
        )["processed"]
        == 1
    )
    assert session.scalar(sa.select(sa.func.count()).select_from(ContentItemPrediction)) == 4
    assert service.repo.model(reg.model_version).status == "candidate"
    assert service.repo.prediction_rows(creator, reg.model_version)


def test_runtime_init_failure_writes_nothing(db):
    _, reg, _, creator, ids = seed(db, 1)
    session = db[0]

    def unavailable():
        raise FileNotFoundError("fixture assets absent")

    result = classify_batch(
        session,
        [session.get(CreatorContentItem, ids[0])],
        {ids[0]: "YOUTUBE"},
        reg.model_version,
        policy(creator),
        runtime_factory=unavailable,
    )
    assert result["batch_skipped"] == "runtime_initialization_failed"
    assert session.scalar(sa.select(sa.func.count()).select_from(ContentItemPrediction)) == 0


def test_review_csv_import_revision_scope(db, tmp_path, monkeypatch):
    from app.models.social_account import SocialAccount
    from scripts import output01_review

    service, reg, user, creator, ids = seed(db, 1)
    session = db[0]
    account = SocialAccount(
        id=uuid4(),
        creator_id=creator,
        platform="INSTAGRAM",
        external_account_id="fixture-review",
        data_provenance="SYNTHETIC",
    )
    session.add(account)
    session.get(CreatorContentItem, ids[0]).social_account_id = account.id
    session.commit()
    service.persist_batch(reg.model_version, [storage(reg, ids[0], score=0.2)])
    service.populate_review_queue(reg.model_version, score_threshold=0.5, seed="fixture")
    monkeypatch.setattr(output01_review, "REVIEW_ROOT", tmp_path)
    path = tmp_path / "review.csv"
    summary = output01_review.export(session, reg.model_version, path)
    assert summary["review_csv_rows"] == 1
    with path.open() as f:
        rows = list(csv.DictReader(f))
    rows[0]["correction_category"] = "fashion"
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    result = output01_review.import_corrections(session, path, user)
    assert result["appended_human_labels"] == 1
    assert service.effective_label(ids[0], "category").source == "human"
    session.get(CreatorContentItem, ids[0]).caption = "New caption after review"
    session.commit()
    with pytest.raises(ValueError, match="Stale review"):
        output01_review.import_corrections(session, path, user)
    assert session.get(MLModelVersion, reg.model_version).status == "candidate"


def test_metadata_exclusion_no_caption_read():
    from scripts.output01_load_dev import exclusion_policy

    creators = [
        {"id": "train", "user_id": "u1", "role": "pool"},
        {"id": "test", "user_id": "u2", "role": "pool"},
        {"id": "alias", "user_id": "u2", "role": "pool"},
        {"id": "external", "user_id": "u3", "role": "test_only"},
    ]
    accounts = [
        {
            "id": c["id"],
            "profile_id": c["id"],
            "platform": "INSTAGRAM",
            "external_account_id": c["id"],
        }
        for c in creators
    ]
    posts = [
        {"id": "post_" + c["id"], "creator_id": c["id"], "social_account_id": c["id"]}
        for c in creators
    ]
    result = exclusion_policy(
        creators,
        accounts,
        [],
        [{"creator_id": "test", "identity_component_id": "test_component", "split": "test"}],
        posts,
    )
    assert result["allowed_post_ids"] == ["post_train"]
    assert set(result["excluded_creator_ids"]) == {"test", "alias", "external"}


def test_backfill_dry_run_interrupt_and_resume(db, tmp_path, monkeypatch):
    from contextlib import nullcontext

    from app.models.social_account import SocialAccount
    from scripts import output01_backfill

    service, reg, _, creator, ids = seed(db, 5)
    session = db[0]
    account = SocialAccount(
        id=uuid4(),
        creator_id=creator,
        platform="INSTAGRAM",
        external_account_id="backfill-fixture",
        data_provenance="SYNTHETIC",
    )
    session.add(account)
    for item_id in ids:
        session.get(CreatorContentItem, item_id).social_account_id = account.id
    session.commit()
    monkeypatch.setattr(
        output01_backfill.sa, "create_engine", lambda *a, **k: SimpleNamespace(dispose=lambda: None)
    )
    monkeypatch.setattr(output01_backfill, "Session", lambda *a, **k: nullcontext(session))
    monkeypatch.setattr(output01_backfill, "ac_candidate_registration", lambda uri: reg)
    rt = FixtureRuntime(reg)
    arguments = {
        "database_url": "postgresql+psycopg://bb_output01_dev:local_phase3_only@127.0.0.1:55440/bb_output01_phase3_dev",
        "model_version": reg.model_version,
        "batch_size": 2,
        "policy": policy(creator),
        "runtime_factory": lambda: rt,
        "report_root": tmp_path,
    }
    report = output01_backfill.run(**arguments, dry_run=True)
    assert report["counts"]["processed"] == 5 and rt.calls == 0
    assert list(tmp_path.iterdir()) == []
    assert session.scalar(sa.select(sa.func.count()).select_from(ContentItemPrediction)) == 0
    original = rt.predict_batch

    def interrupted(records):
        if rt.calls == 1:
            raise KeyboardInterrupt("fixture interrupt after first committed batch")
        return original(records)

    rt.predict_batch = interrupted
    with pytest.raises(KeyboardInterrupt):
        output01_backfill.run(**arguments)
    assert session.scalar(sa.select(sa.func.count()).select_from(ContentItemPrediction)) == 2
    rt.predict_batch = original
    resumed = output01_backfill.run(**arguments, resume=True)
    assert resumed["counts"]["processed"] == 3
    assert resumed["counts"]["same_hash_skipped"] == 2
    again = output01_backfill.run(**arguments, resume=True)
    assert again["counts"].get("processed", 0) == 0
    assert session.scalar(sa.select(sa.func.count()).select_from(ContentItemPrediction)) == 5
    assert service.repo.model(reg.model_version).status == "candidate"


def test_flag_on_simulated_sync_schedules_then_persists(db, monkeypatch):
    from contextlib import nullcontext

    import app.services.output01_shadow as worker

    _, reg, _, creator, ids = seed(db, 1)
    session = db[0]
    from app.models.social_account import SocialAccount

    account = SocialAccount(
        id=uuid4(),
        creator_id=creator,
        platform="YOUTUBE",
        external_account_id="sync-fixture",
        data_provenance="SYNTHETIC",
    )
    session.add(account)
    item = session.get(CreatorContentItem, ids[0])
    item.social_account_id = account.id
    item.caption = "A simulated provider update"
    session.commit()
    monkeypatch.setenv("OUTPUT01_SHADOW_ENABLED", "true")
    monkeypatch.setattr(
        worker.sa, "create_engine", lambda *a, **k: SimpleNamespace(dispose=lambda: None)
    )
    monkeypatch.setattr(worker, "sessionmaker", lambda *a, **k: lambda: nullcontext(session))
    monkeypatch.setattr(worker, "ac_candidate_registration", lambda uri: reg)
    scheduled = []
    rt = FixtureRuntime(reg)
    result = worker.after_sync(
        session, ids, submit=scheduled.append, policy=policy(creator), runtime_factory=lambda: rt
    )
    assert result["status"] == "queued" and rt.calls == 0
    scheduled.pop()()
    assert (
        rt.calls == 1
        and session.scalar(sa.select(sa.func.count()).select_from(ContentItemPrediction)) == 1
    )
    assert (
        worker.Output01StorageService(session).current_prediction(ids[0], reg.model_version)
        is not None
    )


def test_denied_creator_and_post_caption_not_fetched(db):
    _, reg, _, creator, ids = seed(db, 3)
    session = db[0]
    from app.models.social_account import SocialAccount

    account = SocialAccount(
        id=uuid4(),
        creator_id=creator,
        platform="YOUTUBE",
        external_account_id="scope-fixture",
        data_provenance="SYNTHETIC",
    )
    session.add(account)
    for item_id in ids:
        session.get(CreatorContentItem, item_id).social_account_id = account.id
    session.get(CreatorContentItem, ids[1]).metrics_json = {"output01_shadow_role": "test"}
    session.commit()
    repo = fixtures.Output01StorageService(session).repo
    # SQL excludes a Test role and an explicit quarantine ID before loading caption columns.
    rows = repo.items_with_platform(ids, allowed_creators=[creator], excluded_posts=[ids[2]])
    assert [row[0].id for row in rows] == [ids[0]]
    assert repo.items_with_platform(ids, allowed_creators=[], excluded_posts=[]) == []
    assert repo.model(reg.model_version).status == "candidate"
