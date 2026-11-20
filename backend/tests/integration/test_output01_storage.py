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
from app.core.output01_inputs import prepare_input
from app.database.base import Base
from app.models.output01_storage import (
    ContentItemEmbedding,
    ContentItemHumanLabel,
    ContentItemPrediction,
    ContentItemReviewQueue,
    MLModelVersion,
)
from app.schemas.output01_ac import CaptionPrediction
from app.schemas.output01_storage import (
    CreatorAnalysisBrand,
    HumanLabelCreate,
    PredictionStorageItem,
)
from app.services.output01_storage import (
    Output01StorageService,
    ac_candidate_registration,
    sampled_for_review,
)

ROOT = Path(__file__).resolve().parents[3]
NEW_TABLES = {
    "ml_model_versions",
    "content_item_predictions",
    "content_item_embeddings",
    "content_item_human_labels",
    "creator_content_analysis",
    "content_item_review_queue",
}


@pytest.fixture
def db():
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
    session = Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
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
        "unavailable_tags": reg.unavailable_tag_ids,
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


def test_up_down_up_and_metadata_parity(db):
    session, c, cfg = db
    assert (
        c.scalar(sa.text("SELECT version_num FROM alembic_version"))
        == "0017_creator_output_aggregates"
    )
    context = MigrationContext.configure(
        c, opts={"compare_type": True, "compare_server_default": True}
    )
    diffs = compare_metadata(context, Base.metadata)
    assert diffs == []
    command.downgrade(cfg, "0014_output01_storage")
    assert NEW_TABLES <= set(sa.inspect(c).get_table_names())
    assert "prediction_id" not in {
        x["name"] for x in sa.inspect(c).get_columns("content_item_human_labels")
    }
    assert c.scalar(sa.text("SELECT extversion FROM pg_extension WHERE extname='vector'"))
    command.upgrade(cfg, "head")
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


def test_candidate_explicit_activation_and_unique_active(db):
    service, reg, *_ = seed(db)
    assert service.repo.model(reg.model_version).status == "candidate"
    assert service.register_model(reg) is False
    service.activate_model(reg.model_version)
    reg2 = reg.model_copy(update={"model_version": "fixture-version-two"})
    service.register_model(reg2)
    with pytest.raises(IntegrityError), db[0].begin_nested():
        db[0].execute(
            sa.update(MLModelVersion)
            .where(MLModelVersion.model_version == reg2.model_version)
            .values(status="active")
        )
    service.activate_model(reg2.model_version)
    db[0].expire_all()
    assert service.repo.model(reg.model_version).status == "retired"
    assert service.repo.model(reg2.model_version).status == "active"


def test_batch_all_statuses_skip_conflicts_and_preserve_truth(db):
    service, reg, user, creator, items = seed(db, 3)
    rows = [
        storage(reg, items[i], index=i, status=status)
        for i, status in enumerate(("completed", "gated", "failed"))
    ]
    result = service.persist_batch(reg.model_version, rows)
    assert result.inserted == 3 and result.inserted_embedding_count == 1
    assert service.persist_batch(reg.model_version, rows).skipped == 3
    stored = service.repo.prediction_rows(creator, reg.model_version)
    assert {(p.input_index, p.content_item_id, p.status) for p in stored} == {
        (i, items[i], s) for i, s in enumerate(("completed", "gated", "failed"))
    }
    assert db[0].scalar(sa.select(sa.func.count()).select_from(ContentItemEmbedding)) == 1
    assert db[1].scalar(sa.text("SELECT metrics_json FROM creator_content_items LIMIT 1")) == {
        "source_label": "preserve"
    }
    assert db[1].scalar(sa.text("SELECT content_formats FROM creator_profiles LIMIT 1")) == []


def test_batch_rolls_back_predictions_and_vectors_together(db):
    service, reg, _, _, items = seed(db, 1)
    with pytest.raises(IntegrityError):
        service.persist_batch(reg.model_version, [storage(reg, items[0]), storage(reg, uuid4(), 1)])
    assert db[0].scalar(sa.select(sa.func.count()).select_from(ContentItemPrediction)) == 0
    assert db[0].scalar(sa.select(sa.func.count()).select_from(ContentItemEmbedding)) == 0


def test_score_and_format_constraints(db):
    service, reg, _, _, items = seed(db, 2)
    result = service.persist_batch(reg.model_version, [storage(reg, items[0])])
    p = db[0].get(ContentItemPrediction, result.prediction_ids[0])
    values = {col.name: getattr(p, col.name) for col in ContentItemPrediction.__table__.columns}
    values["id"] = uuid4()
    values["model_version"] = "bad"
    # Make a different content item to exercise inserts instead of immutable UPDATE trigger.
    for changes in [
        {"category_score": 1.5},
        {"editorial_format": [{"id": str(i), "score": 0.5} for i in range(3)]},
        {"subject_tags": [{"id": "x", "score": -1}]},
    ]:
        new = copy.deepcopy(values)
        new.update(changes)
        new["model_version"] = reg.model_version
        new["content_item_id"] = items[1]
        with pytest.raises(IntegrityError), db[0].begin_nested():
            db[0].execute(sa.insert(ContentItemPrediction).values(**new))


def test_human_supersedes_immutable_and_effective_read(db):
    service, reg, user, _, items = seed(db, 2)
    service.persist_batch(reg.model_version, [storage(reg, items[0]), storage(reg, items[1])])
    service.activate_model(reg.model_version)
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
    assert db[0].get(ContentItemHumanLabel, second).supersedes_id == first
    with pytest.raises(DBAPIError), db[0].begin_nested():
        db[0].execute(sa.update(ContentItemHumanLabel).values(label_value='"x"'))
    with pytest.raises(DBAPIError), db[0].begin_nested():
        db[0].execute(sa.delete(ContentItemHumanLabel))
    with pytest.raises(DBAPIError), db[0].begin_nested():
        db[0].execute(sa.update(ContentItemPrediction).values(category_id="other"))
    with pytest.raises(DBAPIError), db[0].begin_nested():
        db[0].execute(
            sa.insert(ContentItemHumanLabel).values(
                id=uuid4(),
                content_item_id=items[1],
                head="category",
                label_value="travel",
                labelled_by=user,
                source="manual",
                supersedes_id=first,
            )
        )


def test_completed_only_aggregates_privacy_and_eligibility(db):
    service, reg, user, creator, items = seed(db, 12)
    service.persist_batch(
        reg.model_version,
        [
            storage(reg, items[i], i, cat="health_and_wellness" if i < 2 else "food_and_cooking")
            for i in range(9)
        ]
        + [storage(reg, items[9], 9, "gated"), storage(reg, items[10], 10, "failed")],
    )
    agg = service.recompute_analysis(creator, reg.model_version)
    assert (agg.completed_count, agg.gated_count, agg.failed_count) == (9, 1, 1)
    assert not agg.eligible_for_matching
    assert agg.category_shares["health_and_wellness"].share == pytest.approx(2 / 9)
    assert agg.category_shares["health_and_wellness"].brand_hidden
    public = service.brand_analysis(creator, reg.model_version)
    assert (
        "health_and_wellness" not in public.category_shares and "nutrition" not in public.top_tags
    )
    direct = CreatorAnalysisBrand(
        creator_profile_id=creator,
        model_version=reg.model_version,
        completed_count=9,
        eligible_for_matching=False,
        category_shares={"politics": 0.2, "health_and_wellness": 0.2, "food_and_cooking": 0.6},
        subcategory_shares={},
        top_tags={"religion_and_devotion": 0.1},
    )
    assert direct.category_shares == {"food_and_cooking": 0.6} and not direct.top_tags
    service.persist_batch(reg.model_version, [storage(reg, items[11], 11)])
    assert service.recompute_analysis(creator, reg.model_version).eligible_for_matching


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
    with pytest.raises(ValueError, match="v1.0"):
        service.append_human_label(
            HumanLabelCreate(
                content_item_id=items[0],
                head="category",
                label_value="invented-label",
                labelled_by=user,
                source="manual",
            )
        )


def test_storage_estimate_from_synthetic_fixture_rows(db):
    import json

    service, reg, _, _, items = seed(db, 200)
    service.persist_batch(
        reg.model_version, [storage(reg, item, index) for index, item in enumerate(items)]
    )
    result = {
        "method": "Disposable PostgreSQL synthetic fixture;200rows,one tag/one format/three category scores; extrapolation not a production guarantee",
        "posts": 100000,
        "vector_dimensions": 384,
        "ann_index": False,
        "tables": {},
    }
    for table in ("content_item_predictions", "content_item_embeddings"):
        # Names are a constant allowlist, never request data.
        size = (
            db[1]
            .execute(
                sa.text(
                    f"SELECT count(*), avg(pg_column_size(t)), pg_total_relation_size('{table}'::regclass) FROM {table} t"
                )
            )
            .one()
        )
        result["tables"][table] = {
            "fixture_rows": size[0],
            "average_row_payload_bytes": float(size[1]),
            "fixture_relation_bytes_including_indexes": size[2],
            "linear_payload_bytes_for_100000": round(float(size[1]) * 100000),
            "linear_disk_bytes_for_100000": round(size[2] / size[0] * 100000),
        }
    result["combined_linear_disk_MiB_for_100000"] = (
        sum(x["linear_disk_bytes_for_100000"] for x in result["tables"].values()) / 1024**2
    )
    result["exclusions"] = [
        "WAL",
        "backups",
        "replication",
        "review/human history",
        "creator aggregates",
        "old/new model versions",
        "different tag cardinalities",
        "TOAST/bloat growth",
    ]
    output = ROOT / ".local/output_01/phase3_schema_tests"
    output.mkdir(parents=True, exist_ok=True)
    (output / "storage_estimate.json").write_text(json.dumps(result, indent=2) + "\n")
    assert result["tables"]["content_item_embeddings"]["average_row_payload_bytes"] >= 384 * 4


def test_input_revisions_current_read_stale_human_and_requeue(db):
    from app.models.creator_content_item import CreatorContentItem

    service, reg, user, _, items = seed(db, 1)
    item_id = items[0]
    original = storage(reg, item_id)
    service.persist_batch(reg.model_version, [original])
    service.activate_model(reg.model_version)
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
    assert db[0].scalar(sa.select(sa.func.count()).select_from(ContentItemPrediction)) == 2
    # Hashtag changes that change the model input also require a new revision.
    item.metrics_json = {"hashtags": ["#newrecipe"]}
    db[0].commit()
    assert service.current_prediction(item_id, reg.model_version) is None


def test_revision_downgrade_refuses_history_loss(db):
    service, reg, _, _, items = seed(db, 1)
    first = storage(reg, items[0])
    second = first.model_copy(update={"input_hash": "f" * 64})
    service.persist_batch(reg.model_version, [first, second])
    with pytest.raises(DBAPIError, match="Cannot downgrade"), db[0].begin_nested():
        command.downgrade(db[2], "0014_output01_storage")
