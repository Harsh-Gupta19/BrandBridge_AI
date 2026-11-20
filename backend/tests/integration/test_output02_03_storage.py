"""Real disposable PostgreSQL tests; no models, source databases or hosted access."""

from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy.exc import DBAPIError, IntegrityError
from test_output01_storage import db as _shared_db_fixture
from test_output01_storage import seed, storage

from alembic import command
from app.core.output01_inputs import source_input_hash
from app.database.base import Base
from app.models.output01_storage import MLModelVersion
from app.models.output02_03_storage import CommercialIntentPrediction, LanguagePredictionRecord
from app.schemas.output02_03 import CommercialPrediction, LanguagePrediction
from app.services.output01_storage import Output01StorageService
from app.services.output02_03_storage import AuxiliaryStorageService

db = _shared_db_fixture


def setup(db, output):
    service, reg, user, creator, items = seed(db)
    update = {
        "model_version": "fixture-aux-" + output + "-" + uuid4().hex,
        "task": "output02_commercial_intent" if output == "02" else "output03_language",
        "output_schema_version": "output" + output + "_shadow_v1",
        "preprocessing_version": "output01_preprocess_v1"
        if output == "02"
        else "output03_lang_text_v1",
        "metrics_json": {
            "validation_status": "not_human_reviewed" if output == "02" else "frozen_v1"
        },
        "unavailable_tag_ids": [],
    }
    aux = reg.model_copy(update=update)
    service.register_model(aux)
    return service, reg, aux, user, creator, items


def language(reg, item, index=0):
    return LanguagePrediction(
        content_item_id=str(item),
        input_index=index,
        status="completed",
        language_group="Hindi",
        script="Devanagari",
        iso_languages=["hi"],
        label_source="RULE",
        rule_name="fixture",
        model_version=reg.model_version,
        preprocessing_version=reg.preprocessing_version,
        output_schema_version=reg.output_schema_version,
    )


def commercial(reg, item, index=0):
    return CommercialPrediction(
        content_item_id=str(item),
        input_index=index,
        status="completed",
        commercial_intent="Self-promotion",
        confidence_band="medium",
        score=0.7,
        decided_by="MODEL",
        organic_or_sponsored_candidate="UNKNOWN",
        needs_review=True,
        model_version=reg.model_version,
        preprocessing_version=reg.preprocessing_version,
        output_schema_version=reg.output_schema_version,
    )


def test_auxiliary_migration_roundtrip_parity(db):
    _, c, cfg = db
    assert (
        c.scalar(sa.text("SELECT version_num FROM alembic_version"))
        == "0017_creator_output_aggregates"
    )
    assert (
        compare_metadata(
            MigrationContext.configure(
                c, opts={"compare_type": True, "compare_server_default": True}
            ),
            Base.metadata,
        )
        == []
    )
    command.downgrade(cfg, "0015_output01_input_revisions")
    assert "content_item_language_predictions" not in sa.inspect(c).get_table_names()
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


def test_language_history_revision_human_link_and_effective(db):
    session, c, cfg = db
    _, _, reg, user, _, items = setup(db, "03")
    item = items[0]
    h = source_input_hash("fixture " + str(item), {"source_label": "preserve"})
    service = AuxiliaryStorageService(session)
    assert service.persist("03", [language(reg, item)], {item: h}) == {"inserted": 1, "skipped": 0}
    assert service.persist("03", [language(reg, item)], {item: h}) == {"inserted": 0, "skipped": 1}
    p = session.scalar(sa.select(LanguagePredictionRecord))
    label = service.append_human(
        {
            "content_item_id": item,
            "prediction_id": p.id,
            "input_hash": h,
            "head": "language_group",
            "label_value": "Hinglish",
            "labelled_by": user,
        }
    )
    assert (
        service.effective("03", item, reg.model_version, h, "language_group")["source"] == "human"
    )
    with pytest.raises(ValueError, match="Supersedes"):
        service.append_human(
            {
                "content_item_id": item,
                "prediction_id": p.id,
                "input_hash": h,
                "head": "language_group",
                "label_value": "Hindi",
                "labelled_by": user,
            }
        )
    with pytest.raises(DBAPIError, match="append-only"), session.begin_nested():
        session.execute(sa.update(LanguagePredictionRecord).values(language_group="English"))
    with pytest.raises(DBAPIError, match="Cannot downgrade"), c.begin_nested():
        command.downgrade(cfg, "0015_output01_input_revisions")
    c.execute(
        sa.text("UPDATE creator_content_items SET caption='edited caption' WHERE id=:id"),
        {"id": item},
    )
    new_hash = source_input_hash("edited caption", {})
    assert (
        service.effective("03", item, reg.model_version, new_hash, "language_group")["source"]
        == "unknown"
    )
    with pytest.raises(ValueError, match="revision mismatch"):
        service.append_human(
            {
                "content_item_id": item,
                "prediction_id": p.id,
                "input_hash": new_hash,
                "head": "script",
                "label_value": "Latin",
                "labelled_by": user,
            }
        )
    assert label.language_prediction_id == p.id


def test_commercial_dependencies_activation_and_mapping(db):
    session, c, _ = db
    old, oldreg, reg, user, _, items = setup(db, "02")
    item = items[0]
    old.persist_batch(oldreg.model_version, [storage(oldreg, item)])
    service = AuxiliaryStorageService(session)
    pmap, emap = service.repo.dependencies([item], oldreg.model_version, oldreg.encoder_revision)
    h = source_input_hash("fixture " + str(item), {})
    p = pmap[(item, h)]
    e = emap[(item, h)]
    assert (
        service.persist("02", [commercial(reg, item)], {item: h}, {item: (p, e)})["inserted"] == 1
    )
    saved = session.scalar(sa.select(CommercialIntentPrediction))
    assert saved.organic_or_sponsored_candidate == "UNKNOWN"
    with pytest.raises(ValueError, match="activation refused"):
        Output01StorageService(session).activate_model(reg.model_version)
    assert service.repo.model(reg.model_version).status == "candidate"
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(
            sa.update(MLModelVersion)
            .where(MLModelVersion.model_version == reg.model_version)
            .values(status="active")
        )
    label = service.append_human(
        {
            "content_item_id": item,
            "prediction_id": saved.id,
            "input_hash": h,
            "head": "commercial_intent",
            "label_value": "Organic",
            "labelled_by": user,
        }
    )
    assert label.commercial_prediction_id == saved.id
    with pytest.raises(DBAPIError, match="append-only"), session.begin_nested():
        session.execute(sa.delete(CommercialIntentPrediction))
    assert (
        c.scalar(
            sa.text("SELECT organic_or_sponsored FROM creator_content_items WHERE id=:id"),
            {"id": item},
        )
        == "UNKNOWN"
    )


def test_commercial_rejects_stale_dependency_and_wrong_table_task(db):
    session, _, _ = db
    old, oldreg, reg, _, _, items = setup(db, "02")
    old.persist_batch(oldreg.model_version, [storage(oldreg, items[0])])
    service = AuxiliaryStorageService(session)
    pmap, emap = service.repo.dependencies(
        [items[0]], oldreg.model_version, oldreg.encoder_revision
    )
    h = source_input_hash("fixture " + str(items[0]), {})
    p, e = pmap[(items[0], h)], emap[(items[0], h)]
    other = items[1]
    other_hash = source_input_hash("fixture " + str(other), {})
    with pytest.raises(ValueError, match="dependency revision"):
        service.persist("02", [commercial(reg, other)], {other: other_hash}, {other: (p, e)})
    with pytest.raises(DBAPIError), session.begin_nested():
        session.add(
            LanguagePredictionRecord(
                content_item_id=other,
                model_version=reg.model_version,
                input_hash=other_hash,
                input_index=0,
                status="failed",
                error_code="fixture",
                needs_review=False,
                taxonomy_version="v1.0",
                preprocessing_version=reg.preprocessing_version,
                output_schema_version=reg.output_schema_version,
            )
        )
        session.flush()
