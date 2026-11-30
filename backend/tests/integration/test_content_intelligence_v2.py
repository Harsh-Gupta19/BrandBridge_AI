"""0015_content_intelligence on PostgreSQL + pgvector: deletes, history, registry, storage,
summaries, clusters and retention. Set TEST_DATABASE_URL to run; each test uses its own schema
and rolls back (the worker-lock test uses a second connection on a committed schema)."""

import hashlib
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core import content_policy as policy
from app.models import CreatorContentItem, CreatorProfile, ModelVersion, User
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.services.content_clusters import ContentClusterService
from app.services.content_retention import ContentRetentionService
from app.services.content_signals import ContentSignalsService
from app.services.content_storage import ContentStorageService, PredictionIn, TaxonomyError
from app.services.creator import CreatorService
from tests.support.migrate import downgrade_in_transaction, upgrade_in_transaction

BACKEND = Path(__file__).resolve().parents[2]
FOOD, FIT = "food_and_cooking", "health_and_fitness"
TAXONOMY = {
    "category": {FOOD, FIT, "unclear"},
    "subcategory": {"food_and_cooking__recipes", "health_and_fitness__yoga"},
    "subject_tag": {"millets", "yoga"}, "editorial_format": {"tutorial"},
    "intent": {"teach"}, "commercial_intent": {"organic", "brand_sponsored"},
    "language": {"english", "hinglish"},
}


class StubEncoder:
    """E5SearchEncoder's interface; a topic word decides the vector direction."""

    name = policy.ENCODER_NAME
    revision = policy.ENCODER_REVISION
    recipe = "stub"

    def __init__(self):
        self.calls = 0

    def _vec(self, text, role):
        self.calls += 1
        v = np.full(384, 0.01, dtype=np.float32)
        v[0 if ("millet" in text.lower() or "ragi" in text.lower()) else 1] += 1.0
        v[2] += 0.3 if role == "query" else 0.0
        seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
        v += np.random.default_rng(seed).normal(0, 0.01, 384).astype(np.float32)
        return v / np.linalg.norm(v)

    def documents(self, documents):
        return np.stack([self._vec(d.text, "passage") for d in documents])

    def query(self, text):
        return self._vec(text, "query")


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


def _cfg(connection):
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.attributes["connection"] = connection
    return cfg


@pytest.fixture
def db(engine):
    with engine.connect() as connection:
        transaction = connection.begin()
        schema = f"ci2_{uuid4().hex}"
        default_schema = connection.dialect.default_schema_name
        connection.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(sa.text(f'SET LOCAL search_path TO "{schema}", public'))
        connection.dialect.default_schema_name = schema
        upgrade_in_transaction(_cfg(connection))
        with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
            try:
                yield session
            finally:
                transaction.rollback()
                connection.dialect.default_schema_name = default_schema


def run(db, sql, **params):
    return db.execute(sa.text(sql), params)


def count(db, table, where="true", **params):
    return db.scalar(sa.text(f"SELECT count(*) FROM {table} WHERE {where}"), params)


def model(db, task, version, *, status="candidate", taxonomy="1.1-draft", **extra):
    row = ModelVersion(
        id=uuid4(), model_version=version, algorithm="ac", feature_version="prep-v1",
        trained_at=datetime.now(UTC), task=task, status=status, is_active=status == "active",
        taxonomy_version=taxonomy, encoder_name=policy.ENCODER_NAME,
        encoder_revision=policy.ENCODER_REVISION, **extra)
    db.add(row)
    db.flush()
    return row


def seed(db, food=8, fit=4, gated=1):
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    reviewer = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    creator = CreatorProfile(id=uuid4(), user_id=user.id, display_name="Millet Kitchen")
    db.add_all([user, reviewer, creator])
    db.flush()
    now = datetime.now(UTC)
    approved = {"approved_at": now, "validation_report_uri": "reports/out01.md",
                "activated_at": now}
    m01 = model(db, "output01_caption", "runs/output01/AC@sha256:" + "a" * 144,
                status="active", **approved)
    m02 = model(db, "output02_commercial_intent", "runs/output02@sha256:" + "b" * 100,
                metrics={"validation_status": "not_human_reviewed"})
    m03 = model(db, "output03_language", "runs/output03@sha256:" + "c" * 60,
                status="active", **approved)
    store = ContentStorageService(db, taxonomy_ids=TAXONOMY.get)
    items = []
    plan = ([(FOOD, "Ragi dosa with millet batter")] * food
            + [(FIT, "Morning yoga and squat flow")] * fit + [("unclear", "...")] * gated)
    for n, (category, caption) in enumerate(plan):
        item = CreatorContentItem(id=uuid4(), creator_id=creator.id, caption=f"{caption} {n}",
                                  data_provenance="CREATOR_PROVIDED")
        db.add(item)
        db.flush()
        h = hashlib.sha256(item.caption.encode()).hexdigest()
        gated_row = category == "unclear"
        o1, _ = store.record_prediction(PredictionIn(
            content_item_id=item.id, creator_id=creator.id, model_version_id=m01.id,
            output_type="OUTPUT01", status="GATED" if gated_row else "COMPLETED",
            input_hash=h, label=category, label_score=None if gated_row else 0.9 - n / 100,
            sublabel=None if gated_row else {FOOD: "food_and_cooking__recipes",
                                             FIT: "health_and_fitness__yoga"}[category],
            result={} if gated_row else {
                "subject_tags": [{"id": "millets" if category == FOOD else "yoga",
                                  "score": 0.8}],
                "editorial_formats": [{"id": "tutorial", "score": 0.7}],
                "intent": {"id": "teach", "score": 0.6}},
            taxonomy_version="1.1-draft"))
        store.record_prediction(PredictionIn(
            content_item_id=item.id, creator_id=creator.id, model_version_id=m03.id,
            output_type="LANGUAGE", status="COMPLETED", input_hash=h, label="english",
            label_score=0.95, sublabel="Latin"))
        store.record_prediction(PredictionIn(
            content_item_id=item.id, creator_id=creator.id, model_version_id=m02.id,
            output_type="COMMERCIAL_INTENT", status="COMPLETED", input_hash=h,
            label="brand_sponsored" if n == 0 else "organic", label_score=0.9,
            result={"sponsored_candidate": "SPONSORED" if n == 0 else "ORGANIC"},
            dependency_prediction_id=o1.id))
        vec = StubEncoder().query(item.caption)
        store.record_embedding(content_item_id=item.id, creator_id=creator.id,
                               model_version_id=m01.id, role="query", input_hash=h, vector=vec)
        items.append((item, h, o1))
    store.record_label(content_item_id=items[0][0].id, creator_id=creator.id,
                       field="SUBCATEGORY", value="food_and_cooking__recipes",
                       input_hash=items[0][1], source="REVIEWER", labelled_by=reviewer.id,
                       prediction_id=items[0][2].id)
    db.commit()
    return {"creator": creator, "reviewer": reviewer, "items": items, "m01": m01, "m02": m02,
            "m03": m03}


# ---- deletes and foreign keys --------------------------------------------------------------

def test_delete_creator_after_predictions_exist(db):
    s = seed(db)
    ContentClusterService(db, StubEncoder()).rebuild(s["creator"].id)
    assert count(db, "content_item_predictions") == 39
    run(db, "DELETE FROM creator_profiles WHERE id = :c", c=s["creator"].id)
    for table in ("content_item_predictions", "content_item_embeddings",
                  "content_item_human_labels", "creator_content_items",
                  "creator_content_clusters"):
        assert count(db, table) == 0, table
    assert count(db, "model_versions") == 3


def test_delete_one_post_removes_its_rows_including_the_output02_dependency(db):
    s = seed(db)
    run(db, "DELETE FROM creator_content_items WHERE id = :i", i=s["items"][1][0].id)
    assert count(db, "content_item_predictions") == 36
    assert count(db, "content_item_embeddings") == 12


def test_model_with_outputs_cannot_be_deleted_and_output01_with_dependents_neither(db):
    s = seed(db)
    with pytest.raises(IntegrityError, match="fk_item_pred_model|fk_item_emb_model"), \
            db.begin_nested():
        run(db, "DELETE FROM model_versions WHERE id = :m", m=s["m01"].id)
    with pytest.raises(IntegrityError, match="fk_item_pred_dependency"), db.begin_nested():
        run(db, "DELETE FROM content_item_predictions WHERE id = :p", p=s["items"][3][2].id)


def test_reviewer_delete_sets_labelled_by_null_and_keeps_the_label(db):
    s = seed(db)
    run(db, "DELETE FROM users WHERE id = :u", u=s["reviewer"].id)
    row = db.execute(sa.text("SELECT labelled_by, value FROM content_item_human_labels")).one()
    assert row.labelled_by is None and row.value == "food_and_cooking__recipes"


def test_wrong_creator_is_rejected(db):
    s = seed(db)
    other = User(id=uuid4(), email="o@example.test", hashed_password="x")
    db.add(other)
    db.flush()
    run(db, "INSERT INTO creator_profiles (id, user_id, display_name) VALUES (:c, :u, 'O')",
        c=other.id, u=other.id)
    with pytest.raises(IntegrityError, match="fk_item_pred_item"), db.begin_nested():
        run(db, """INSERT INTO content_item_predictions (id, content_item_id, creator_id,
            model_version_id, output_type, input_hash, status, label, is_current) VALUES
            (gen_random_uuid(), :i, :c, :m, 'OUTPUT01', 'h', 'COMPLETED', 'food_and_cooking',
             false)""",
            i=s["items"][0][0].id, c=other.id, m=s["m01"].id)


# ---- history guard ---------------------------------------------------------------------------

def test_history_rows_only_retire(db):
    s = seed(db)
    pid = s["items"][2][2].id
    with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
        run(db, "UPDATE content_item_predictions SET label = 'x' WHERE id = :p", p=pid)
    with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
        run(db, "UPDATE content_item_human_labels SET value = '\"y\"'")
    run(db, "UPDATE content_item_predictions SET is_current = false WHERE id = :p", p=pid)
    with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
        run(db, "UPDATE content_item_predictions SET is_current = true WHERE id = :p", p=pid)
    with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
        run(db, "UPDATE content_item_human_labels SET labelled_by = :u",
            u=s["creator"].user_id)


# ---- registry --------------------------------------------------------------------------------

def test_registry_rules(db):
    s = seed(db)
    assert len(s["m01"].model_version) == 168
    with pytest.raises(IntegrityError, match="ck_model_output02_reviewed"), db.begin_nested():
        run(db, """UPDATE model_versions SET status = 'active', is_active = true,
            approved_at = now(), validation_report_uri = 'r' WHERE id = :m""", m=s["m02"].id)
    with pytest.raises(IntegrityError, match="ck_model_activation_approved"), \
            db.begin_nested():
        model(db, "output02_commercial_intent", "o2-v2", status="active",
              metrics={"validation_status": "human_reviewed"})
    with pytest.raises(IntegrityError, match="uq_model_active_task"), db.begin_nested():
        model(db, "output01_caption", "o1-v2", status="active", approved_at=datetime.now(UTC),
              validation_report_uri="r")
    with pytest.raises(IntegrityError, match="ck_model_active_status"), db.begin_nested():
        run(db, "UPDATE model_versions SET is_active = false WHERE id = :m", m=s["m01"].id)
    ranker = ModelVersion(id=uuid4(), model_version="xgb-1", algorithm="xgb",
                          feature_version="feat-v1", trained_at=datetime.now(UTC),
                          is_active=True, status="active")
    db.add(ranker)
    db.flush()
    assert ranker.task == "match_ranker"


# ---- storage service ---------------------------------------------------------------------------

def test_storage_is_idempotent_swaps_on_new_caption_and_checks_taxonomy(db):
    s = seed(db)
    store = ContentStorageService(db, taxonomy_ids=TAXONOMY.get)
    item, h, o1 = s["items"][2]
    base = dict(content_item_id=item.id, creator_id=s["creator"].id,
                model_version_id=s["m01"].id, output_type="OUTPUT01", status="COMPLETED",
                label=FOOD, label_score=0.8, sublabel="food_and_cooking__recipes")
    row, written = store.record_prediction(PredictionIn(input_hash=h, **base))
    assert row.id == o1.id and not written
    with pytest.raises(TaxonomyError, match="not_a_category"):
        store.record_prediction(PredictionIn(input_hash="h-new", **{**base,
                                                                    "label": "not_a_category"}))
    _, written = store.record_prediction(PredictionIn(input_hash="h-new", **base))
    assert written
    assert count(db, "content_item_predictions", "content_item_id = :i AND output_type = "
                 "'OUTPUT01'", i=item.id) == 2
    assert count(db, "content_item_predictions", "content_item_id = :i AND output_type = "
                 "'OUTPUT01' AND is_current", i=item.id) == 1
    # A candidate model's row is current beside the active model's row (shadow runs).
    shadow = model(db, "output01_caption", "o1-shadow")
    store.record_prediction(PredictionIn(input_hash=h, **{**base, "model_version_id": shadow.id}))
    assert count(db, "content_item_predictions", "content_item_id = :i AND output_type = "
                 "'OUTPUT01' AND is_current", i=item.id) == 2


# ---- summaries ---------------------------------------------------------------------------------

def test_summary_reads_active_models_survives_reanalysis_and_detects_staleness(db):
    s = seed(db)
    creator_id = s["creator"].id
    service = ContentSignalsService(db)
    assert service.refresh_creator(creator_id)["status"] == "refreshed"
    summary = db.get(CreatorProfile, creator_id).content_analysis["output01"]
    assert summary["category_shares"] == {FOOD: 0.6667, FIT: 0.3333}
    assert set(summary["model_versions"]) == {"OUTPUT01", "LANGUAGE"}  # Output02 is candidate
    assert summary["sponsored_share"] is None
    assert service.refresh_creator(creator_id)["status"] == "unchanged"
    # An experiment that names the candidate Output02 model sees its rows.
    experiment = ContentSignalsService(db, model_ids=[s["m01"].id, s["m02"].id])
    pairs, _, _ = experiment.signals(creator_id)
    assert sum(sig.sponsored_candidate == "SPONSORED" for _, sig in pairs) == 1
    # The keyword re-analysis of the setup screen keeps the Output01 summary.
    profile = db.get(CreatorProfile, creator_id)
    CreatorService(db)._after_import(profile)
    db.flush()
    assert profile.content_analysis["output01"]["input_digest"] == summary["input_digest"]
    # A new correction makes the summary stale.
    store = ContentStorageService(db, taxonomy_ids=TAXONOMY.get)
    item, h, o1 = s["items"][1]
    store.record_label(content_item_id=item.id, creator_id=creator_id, field="CATEGORY",
                       value=FIT, input_hash=h, source="CREATOR", labelled_by=None,
                       prediction_id=o1.id)
    db.commit()
    assert service.is_stale(creator_id)


# ---- clusters ----------------------------------------------------------------------------------

def test_clusters_passage_and_query_roles(db):
    s = seed(db)
    creator_id = s["creator"].id
    encoder = StubEncoder()
    service = ContentClusterService(db, encoder, role="passage")
    assert service.rebuild(creator_id) == {"status": "rebuilt", "clusters": 2}
    passage_calls = encoder.calls
    assert passage_calls == 12  # stored query vectors are never reused as passages
    assert service.rebuild(creator_id) == {"status": "unchanged", "clusters": 2}
    repo = ContentIntelligenceRepository(db)
    sims = repo.cluster_similarities(encoder.query("millet snack launch"), [creator_id],
                                     role="passage")
    assert max(sims[creator_id], key=lambda r: r[2])[0] == FOOD
    query_encoder = StubEncoder()
    assert ContentClusterService(db, query_encoder, role="query").rebuild(creator_id) == {
        "status": "rebuilt", "clusters": 2}
    assert query_encoder.calls == 0  # the worker's stored query vectors are reused
    clusters = repo.current_clusters(creator_id)
    assert {c.embedding_role for c in clusters} == {"query"}
    assert count(db, "creator_content_clusters") == 4

    class OtherRevision(StubEncoder):
        revision = "614241f622f53c4eeff9890bdc4f31cfecc418b3"

    with pytest.raises(ValueError, match="pinned"):
        ContentClusterService(db, OtherRevision())


# ---- retention ---------------------------------------------------------------------------------

def test_prune_keeps_what_is_needed(db):
    s = seed(db)
    store = ContentStorageService(db, taxonomy_ids=TAXONOMY.get)
    # Old caption revision for item 2 (non-current OUTPUT01 + LANGUAGE rows).
    item, h, _ = s["items"][2]
    for output_type, model_id, label in (("OUTPUT01", s["m01"].id, FOOD),
                                         ("LANGUAGE", s["m03"].id, "english")):
        store.record_prediction(PredictionIn(
            content_item_id=item.id, creator_id=s["creator"].id, model_version_id=model_id,
            output_type=output_type, status="COMPLETED", input_hash="h-edited", label=label,
            label_score=0.8, sublabel="food_and_cooking__recipes"
            if output_type == "OUTPUT01" else "Latin"))
    db.commit()
    retention = ContentRetentionService(db)
    later = datetime.now(UTC) + timedelta(days=200)
    dry = retention.prune(timedelta(days=90), now=later)
    # Old OUTPUT01 row of item 2 is still the dependency of a current Output02 row: kept.
    assert dry == {"content_item_predictions_commercial": 0,
                   "content_item_predictions_language": 1,
                   "content_item_predictions_output01": 0, "content_item_embeddings": 0}
    # Retire the Output02 candidate long ago: its rows go, then the old Output01 row can go too,
    # but the labelled Output01 row of item 0 stays.
    run(db, """UPDATE model_versions SET status = 'retired', retired_at = now() - interval
        '1 day' WHERE id = :m""", m=s["m02"].id)
    db.commit()
    applied = retention.prune(timedelta(days=90), apply=True, now=later)
    assert applied["content_item_predictions_commercial"] == 13
    assert applied["content_item_predictions_language"] == 1
    assert applied["content_item_predictions_output01"] == 1
    assert count(db, "content_item_predictions", "id = :p", p=s["items"][0][2].id) == 1
    assert count(db, "content_item_predictions", "is_current AND output_type = 'OUTPUT01'") == 13


def test_downgrade_refused_while_content_exists(db):
    seed(db)
    connection = db.connection()
    with pytest.raises(DBAPIError, match="Content data exists"), db.begin_nested():
        downgrade_in_transaction(_cfg(connection), "0014_search_representations")


def test_prune_refuses_while_a_worker_holds_the_lock(engine):
    worker = engine.connect()
    try:
        repo_worker = ContentIntelligenceRepository(Session(bind=worker))
        repo_worker.hold_worker_lock()
        with engine.connect() as connection, Session(bind=connection) as session:
            assert ContentIntelligenceRepository(session).try_exclusive_worker_lock() is False
            session.rollback()
        repo_worker.release_worker_lock()
        with engine.connect() as connection, Session(bind=connection) as session:
            assert ContentIntelligenceRepository(session).try_exclusive_worker_lock() is True
            session.rollback()
    finally:
        worker.close()
