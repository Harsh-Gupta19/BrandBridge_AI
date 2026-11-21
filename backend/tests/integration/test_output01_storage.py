"""Real PostgreSQL tests in the dedicated disposable container only; no SQLite fallback."""

import copy
import os
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app import research_migrations
from app.core.content_schema import CONTENT_HEAD
from app.core.output01_inputs import prepare_input
from app.database.base import Base
from app.models.output01_storage import (
    ContentItemHumanLabel,
    ContentItemPrediction,
    ContentModelVersion,
    hash_bytes,
)
from app.models.research import ContentItemEmbedding, ContentItemReviewQueue
from app.schemas.output01_ac import CaptionPrediction
from app.schemas.output01_storage import HumanLabelCreate, PredictionStorageItem
from app.services.output01_storage import (
    Output01StorageService,
    ac_candidate_registration,
    sampled_for_review,
)

ROOT = Path(__file__).resolve().parents[3]
MAIN_HEAD = "0014_search_representations"
NEW_TABLES = {
    "taxonomy_terms",
    "content_model_versions",
    "content_item_predictions",
    "content_item_commercial_predictions",
    "content_item_language_predictions",
    "content_item_human_labels",
    "creator_content_snapshots",
    "content_processing_jobs",
}
DROPPED = {
    "ml_model_versions",
    "creator_content_analysis",
    "content_item_embeddings",
    "content_item_review_queue",
    "creator_output_snapshots",
    "content_item_commercial_intent_predictions",
}
REPORT = "file:///fixture/validation-report.html"


def _database(research):
    url = os.getenv("OUTPUT01_STORAGE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Explicit dedicated local Postgres URL not supplied; no fallback")
    u = make_url(url)
    assert (
        u.host in ("localhost", "127.0.0.1")
        and u.port == 55439
        and u.database == "bb_output01_phase2_test"
    )
    engine = sa.create_engine(url)
    schema = "p2_" + uuid4().hex
    with engine.begin() as c:
        assert (
            c.scalar(sa.text("SELECT count(*) FROM pg_available_extensions WHERE name='vector'"))
            == 1
        ), "pgvector unavailable: stop, no array fallback"
        c.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"))
    connection = engine.connect()
    tx = connection.begin()
    connection.exec_driver_sql("CREATE SCHEMA " + schema)
    connection.exec_driver_sql("SET search_path TO " + schema + ",public")
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "backend/alembic"))
    cfg.attributes["connection"] = connection
    command.upgrade(cfg, "head")
    if research:
        research_migrations.upgrade(connection)
    session = Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    return engine, connection, tx, session, cfg


@pytest.fixture
def db():
    """Product schema plus the local research tree (as on the local development database)."""
    engine, connection, tx, session, cfg = _database(research=True)
    yield session, connection, cfg
    session.close()
    tx.rollback()
    connection.close()
    engine.dispose()


@pytest.fixture
def product_db():
    """Product schema only (as in Supabase): no research tables."""
    engine, connection, tx, session, cfg = _database(research=False)
    yield session, connection, cfg
    session.close()
    tx.rollback()
    connection.close()
    engine.dispose()


def seed(db, count=12):
    session, c, _ = db
    user, creator = uuid4(), uuid4()
    c.execute(
        sa.text("INSERT INTO users(id,email,hashed_password) VALUES(:id,:email,'fixture')"),
        {"id": user, "email": str(user) + "@example.invalid"},
    )
    c.execute(
        sa.text(
            "INSERT INTO creator_profiles(id,user_id,display_name) VALUES(:id,:user,'fixture')"
        ),
        {"id": creator, "user": user},
    )
    items = [uuid4() for _ in range(count)]
    for i in items:
        c.execute(
            sa.text(
                "INSERT INTO creator_content_items(id,creator_id,data_provenance,metrics_json,caption) VALUES(:id,:creator,'SYNTHETIC','{\"source_label\":\"preserve\"}',:caption)"
            ),
            {"id": i, "creator": creator, "caption": "fixture " + str(i)},
        )
    service = Output01StorageService(session)
    reg = ac_candidate_registration("gdrive://fixture-bundle-master")
    service.register_model(reg)
    return service, reg, user, creator, items


def storage(reg, item, index=0, status="completed", cat="food_and_cooking", score=0.8):
    version = reg.model_version
    sub = cat + "__recipes" if cat == "food_and_cooking" else cat + "__yoga_and_meditation"

    def lab(label):
        return {"id": label, "name": label, "score": score}

    values = {
        "input_index": index,
        "content_item_id": str(item),
        "status": status,
        "model_version": version,
        "preprocessing_version": reg.preprocessing_version,
        "head_execution_status": dict.fromkeys(
            ("category", "subcategory", "subject_tags", "editorial_format", "intent"),
            "executed" if status == "completed" else "not_executed",
        ),
        "unavailable_tags": reg.unavailable_label_ids,
        "timing_ms": 1,
    }
    if status == "completed":
        values.update(
            category=lab(cat),
            category_top3=[lab(cat), lab("fashion"), lab("other")],
            subcategory=lab(sub),
            intent=lab("teach"),
            subject_tags=[lab("nutrition") if cat == "health_and_wellness" else lab("street_food")],
            editorial_format=[lab("tutorial_and_how_to")],
            original_token_count=20,
            truncated=False,
        )
    elif status == "gated":
        values.update(
            category={"id": "unclear", "name": "Unclear", "score": None},
            gate_reason="no_unicode_letter_after_gate_cleanup",
        )
    else:
        values["error_code"] = "invalid_input"
    row = CaptionPrediction.model_validate(values)
    return PredictionStorageItem(
        prediction=row,
        input_hash=prepare_input("fixture " + str(item), {})["input_hash"],
        embedding=[1.0] + [0.0] * 383 if status == "completed" else None,
    )


def count(session, model):
    return session.scalar(sa.select(sa.func.count()).select_from(model))


def test_up_down_up_and_metadata_parity(db):
    session, c, cfg = db
    assert c.scalar(sa.text("SELECT version_num FROM alembic_version")) == CONTENT_HEAD
    context = MigrationContext.configure(
        c, opts={"compare_type": True, "compare_server_default": True}
    )
    assert compare_metadata(context, Base.metadata) == []
    tables = set(sa.inspect(c).get_table_names())
    assert NEW_TABLES <= tables and not (DROPPED & tables)
    assert c.scalar(sa.text("SELECT count(*) FROM taxonomy_terms")) == 211
    research_migrations.downgrade(c)
    command.downgrade(cfg, MAIN_HEAD)
    assert not (NEW_TABLES & set(sa.inspect(c).get_table_names()))
    assert c.scalar(sa.text("SELECT extversion FROM pg_extension WHERE extname='vector'"))
    command.upgrade(cfg, "head")
    research_migrations.upgrade(c)
    assert NEW_TABLES <= set(sa.inspect(c).get_table_names())
    assert (
        compare_metadata(
            MigrationContext.configure(
                c, opts={"compare_type": True, "compare_server_default": True}
            ),
            Base.metadata,
        )
        == []
    )


def test_taxonomy_seed_is_idempotent(db):
    import importlib.util

    _, c, _ = db
    path = ROOT / "backend/alembic/versions/cu_0001_content_understanding.py"
    spec = importlib.util.spec_from_file_location("cu_0001", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    c.exec_driver_sql(module.seed_taxonomy_sql())
    assert c.scalar(sa.text("SELECT count(*) FROM taxonomy_terms")) == 211
    assert c.scalar(
        sa.text("SELECT iso_codes FROM taxonomy_terms WHERE kind='language' AND term_id='hinglish'")
    ) == ["hi", "en"]


def test_candidate_activation_requires_approval_and_unique_active(db):
    service, reg, user, *_ = seed(db)
    assert service.repo.model(reg.model_version).status == "candidate"
    assert service.register_model(reg) is False
    with pytest.raises(ValueError, match="validation report"):
        service.activate_model(reg.model_version, approved_by=user, validation_report_uri="")
    with pytest.raises(IntegrityError), db[0].begin_nested():
        db[0].execute(
            sa.update(ContentModelVersion)
            .where(ContentModelVersion.model_version == reg.model_version)
            .values(status="active")
        )
    service.activate_model(reg.model_version, approved_by=user, validation_report_uri=REPORT)
    reg2 = reg.model_copy(update={"model_version": "fixture-version-two"})
    service.register_model(reg2)
    with pytest.raises(IntegrityError), db[0].begin_nested():
        db[0].execute(
            sa.update(ContentModelVersion)
            .where(ContentModelVersion.model_version == reg2.model_version)
            .values(status="active", approved_at=sa.func.now(), validation_report_uri=REPORT)
        )
    service.activate_model(reg2.model_version, approved_by=user, validation_report_uri=REPORT)
    db[0].expire_all()
    assert service.repo.model(reg.model_version).status == "retired"
    active = service.repo.model(reg2.model_version)
    assert active.status == "active" and active.approved_by == user
    assert active.provenance == "AI_DERIVED"


def test_batch_all_statuses_skip_conflicts_and_preserve_truth(db):
    service, reg, user, creator, items = seed(db, 3)
    rows = [
        storage(reg, items[i], index=i, status=status)
        for i, status in enumerate(("completed", "gated", "failed"))
    ]
    result = service.persist_batch(reg.model_version, rows)
    assert result.inserted == 3 and result.inserted_embedding_count == 1
    assert service.persist_batch(reg.model_version, rows).skipped == 3
    stored = service.repo.predictions_for(reg.model_version)
    assert {(p.input_index, p.content_item_id, p.status) for p in stored} == {
        (i, items[i], s) for i, s in enumerate(("completed", "gated", "failed"))
    }
    assert all(p.model_version == reg.model_version for p in stored)
    assert all(len(p.input_sha256) == 32 for p in stored)
    assert count(db[0], ContentItemEmbedding) == 1
    assert db[1].scalar(sa.text("SELECT metrics_json FROM creator_content_items LIMIT 1")) == {
        "source_label": "preserve"
    }
    assert db[1].scalar(sa.text("SELECT content_formats FROM creator_profiles LIMIT 1")) == []


def test_product_schema_stores_no_vectors_and_no_review_queue(product_db):
    from app.services import content_vectors

    content_vectors.clear()
    service, reg, _, _, items = seed(product_db, 1)
    row = storage(reg, items[0])
    result = service.persist_batch(reg.model_version, [row])
    assert result.inserted == 1 and result.inserted_embedding_count == 0
    assert product_db[1].scalar(
        sa.text("SELECT to_regclass('research.content_item_embeddings')")
    ) is None
    # The vector is handed to Output02 in memory instead.
    assert content_vectors.take(items[0], row.input_hash) is not None
    assert service.populate_review_queue(reg.model_version, score_threshold=1, seed="x") == 0


def test_batch_rolls_back_predictions_and_vectors_together(db):
    service, reg, _, _, items = seed(db, 1)
    with pytest.raises(IntegrityError):
        service.persist_batch(reg.model_version, [storage(reg, items[0]), storage(reg, uuid4(), 1)])
    assert count(db[0], ContentItemPrediction) == 0
    assert count(db[0], ContentItemEmbedding) == 0


def test_score_format_hash_and_taxonomy_constraints(db):
    service, reg, _, _, items = seed(db, 2)
    result = service.persist_batch(reg.model_version, [storage(reg, items[0])])
    p = db[0].get(ContentItemPrediction, result.prediction_ids[0])
    values = {col.name: getattr(p, col.name) for col in ContentItemPrediction.__table__.columns}
    values["id"] = uuid4()
    values["content_item_id"] = items[1]
    for changes in [
        {"category_score": 1.5},
        {"editorial_formats": [{"id": "tutorial_and_how_to", "score": 0.5}] * 3},
        {"subject_tags": [{"id": "street_food", "score": -1}]},
        {"input_sha256": b"short"},
        {"input_sha256": None},  # only failed rows may lack a hash
        {"category_id": "Food & cooking"},  # display names are not taxonomy ids
        {"subject_tags": [{"id": "invented_tag", "score": 0.5}]},
    ]:
        new = copy.deepcopy(values)
        new.update(changes)
        with pytest.raises((IntegrityError, DBAPIError)), db[0].begin_nested():
            db[0].execute(sa.insert(ContentItemPrediction).values(**new))


def test_human_supersedes_immutable_and_effective_read(db):
    service, reg, user, _, items = seed(db, 2)
    service.persist_batch(reg.model_version, [storage(reg, items[0]), storage(reg, items[1])])
    service.activate_model(reg.model_version, approved_by=user, validation_report_uri=REPORT)
    assert service.effective_label(items[0], "category").value == "food_and_cooking"
    req = HumanLabelCreate(
        content_item_id=items[0],
        head="category",
        label_value="fashion",
        labelled_by=user,
        source="manual",
        model_version=reg.model_version,
    )
    first = service.append_human_label(req)
    second = service.append_human_label(req.model_copy(update={"label_value": "travel"}))
    latest = service.effective_label(items[0], "category")
    assert latest.value == "travel" and latest.source == "human"
    assert latest.model_version == reg.model_version
    stored = db[0].get(ContentItemHumanLabel, second)
    assert stored.supersedes_id == first and stored.prediction_table == "output01"
    with pytest.raises(DBAPIError), db[0].begin_nested():
        db[0].execute(sa.update(ContentItemHumanLabel).values(label_value='"x"'))
    with pytest.raises(DBAPIError), db[0].begin_nested():
        db[0].execute(sa.delete(ContentItemHumanLabel))
    with pytest.raises(DBAPIError), db[0].begin_nested():
        db[0].execute(sa.update(ContentItemPrediction).values(category_id="other"))
    target = service.current_prediction(items[1], reg.model_version)
    with pytest.raises(DBAPIError), db[0].begin_nested():
        db[0].execute(
            sa.insert(ContentItemHumanLabel).values(
                id=uuid4(),
                content_item_id=items[1],
                prediction_table="output01",
                prediction_id=target.id,
                input_sha256=target.input_sha256,
                head="category",
                label_value="travel",
                labelled_by=user,
                source="manual",
                supersedes_id=first,
            )
        )
    with pytest.raises(DBAPIError), db[0].begin_nested():
        db[0].execute(  # target belongs to another post
            sa.insert(ContentItemHumanLabel).values(
                id=uuid4(),
                content_item_id=items[0],
                prediction_table="output01",
                prediction_id=target.id,
                input_sha256=target.input_sha256,
                head="intent",
                label_value="inform",
                labelled_by=user,
                source="manual",
            )
        )


def test_review_queue_config_determinism_and_resolution(db):
    service, reg, user, creator, items = seed(db, 12)
    service.persist_batch(
        reg.model_version, [storage(reg, i, n, score=0.2) for n, i in enumerate(items)]
    )
    assert service.populate_review_queue(reg.model_version, score_threshold=0.5, seed="fixed") == 12
    assert service.populate_review_queue(reg.model_version, score_threshold=0.5, seed="fixed") == 0
    assert [sampled_for_review(i, reg.model_version, "fixed") for i in items] == [
        sampled_for_review(i, reg.model_version, "fixed") for i in items
    ]
    request = HumanLabelCreate(
        content_item_id=items[0],
        head="intent",
        label_value="inform",
        labelled_by=user,
        source="review_queue",
        model_version=reg.model_version,
    )
    label_id = service.append_human_label(request)
    q = (
        db[0]
        .execute(
            sa.select(ContentItemReviewQueue)
            .join(
                ContentItemPrediction,
                ContentItemReviewQueue.prediction_id == ContentItemPrediction.id,
            )
            .where(ContentItemPrediction.content_item_id == items[0])
        )
        .scalar_one()
    )
    assert q.status == "done" and q.resolved_by_label_id == label_id


def test_random_review_sample_fixed_reference_and_no_active_fallback(db):
    from uuid import UUID

    hits = [i for i in range(200) if sampled_for_review(UUID(int=i), "fixed-model", "fixed-seed")]
    assert hits == [10, 18, 25, 34, 77, 80, 98, 152, 177, 194]
    service, reg, _, _, items = seed(db, 1)
    service.persist_batch(reg.model_version, [storage(reg, items[0])])
    assert service.effective_label(items[0], "category").source == "unknown"


def test_registry_drift_and_invalid_human_labels_rejected(db):
    service, reg, user, _, items = seed(db, 1)
    with pytest.raises(ValueError, match="immutable"):
        service.register_model(reg.model_copy(update={"storage_uri": "gdrive://different-master"}))
    with pytest.raises(ValueError, match="taxonomy"):
        service.append_human_label(
            HumanLabelCreate(
                content_item_id=items[0],
                head="category",
                label_value="Food & cooking",
                labelled_by=user,
                source="manual",
            )
        )


def test_views_expose_current_outputs_and_evidence(db):
    service, reg, _, creator, items = seed(db, 2)
    service.persist_batch(reg.model_version, [storage(reg, items[0])])
    row = db[1].execute(
        sa.text(
            "SELECT content_item_id, creator_id, category_id, output01_status "
            "FROM content_item_outputs_current"
        )
    ).one()
    assert (row.content_item_id, row.creator_id, row.category_id, row.output01_status) == (
        items[0],
        creator,
        "food_and_cooking",
        "completed",
    )
    assert db[1].scalar(sa.text("SELECT count(*) FROM creator_content_evidence_current")) == 0


def test_input_revisions_current_read_stale_human_and_requeue(db):
    from app.models.creator_content_item import CreatorContentItem

    service, reg, user, _, items = seed(db, 1)
    item_id = items[0]
    original = storage(reg, item_id)
    service.persist_batch(reg.model_version, [original])
    service.activate_model(reg.model_version, approved_by=user, validation_report_uri=REPORT)
    reviewed = service.current_prediction(item_id, reg.model_version)
    human_id = service.append_human_label(
        HumanLabelCreate(
            content_item_id=item_id,
            prediction_id=reviewed.id,
            input_hash=original.input_hash,
            head="category",
            label_value="fashion",
            labelled_by=user,
            source="review_queue",
            model_version=reg.model_version,
        )
    )
    assert service.effective_label(item_id, "category").source == "human"
    item = db[0].get(CreatorContentItem, item_id)
    item.caption = "A completely new cooking recipe caption"
    db[0].commit()
    assert service.current_prediction(item_id, reg.model_version) is None
    assert service.effective_label(item_id, "category").source == "unknown"
    changed = original.model_copy(
        update={"input_hash": prepare_input(item.caption, item.metrics_json)["input_hash"]}
    )
    assert service.persist_batch(reg.model_version, [changed]).inserted == 1
    assert service.persist_batch(reg.model_version, [changed]).skipped == 1
    current = service.current_prediction(item_id, reg.model_version)
    assert current.id != reviewed.id
    assert service.effective_label(item_id, "category").source == "model"
    service.populate_review_queue(reg.model_version, score_threshold=0, seed="revision-fixture")
    queue = db[0].scalar(
        sa.select(ContentItemReviewQueue).where(ContentItemReviewQueue.prediction_id == current.id)
    )
    assert "input_changed_after_human_label" in queue.reasons
    second = service.append_human_label(
        HumanLabelCreate(
            content_item_id=item_id,
            prediction_id=current.id,
            input_hash=changed.input_hash,
            head="category",
            label_value="food_and_cooking",
            labelled_by=user,
            source="review_queue",
            model_version=reg.model_version,
        )
    )
    assert db[0].get(ContentItemHumanLabel, second).supersedes_id is None
    assert db[0].get(ContentItemHumanLabel, human_id).input_hash == original.input_hash
    assert service.effective_label(item_id, "category").human_label_id == second
    assert count(db[0], ContentItemPrediction) == 2
    # Hashtag changes that change the model input also require a new revision.
    item.metrics_json = {"hashtags": ["#newrecipe"]}
    db[0].commit()
    assert service.current_prediction(item_id, reg.model_version) is None


def test_downgrade_refuses_history_loss(db):
    service, reg, _, _, items = seed(db, 1)
    first = storage(reg, items[0])
    second = first.model_copy(update={"input_hash": "f" * 64})
    service.persist_batch(reg.model_version, [first, second])
    assert {hash_bytes(first.input_hash), hash_bytes("f" * 64)} == {
        p.input_sha256 for p in service.repo.predictions_for(reg.model_version)
    }
    research_migrations.downgrade(db[1])
    with pytest.raises(DBAPIError, match="Refusing to discard"), db[0].begin_nested():
        command.downgrade(db[2], MAIN_HEAD)
