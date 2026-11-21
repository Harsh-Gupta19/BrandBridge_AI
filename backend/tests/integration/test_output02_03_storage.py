"""Real disposable PostgreSQL tests; no models, source databases or hosted access."""

from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError, IntegrityError
from test_output01_storage import REPORT, seed, storage
from test_output01_storage import db as _shared_db_fixture

from alembic import command
from app import research_migrations
from app.core.output01_inputs import source_input_hash
from app.models.output01_storage import ContentItemHumanLabel, ContentModelVersion, hash_bytes
from app.models.output02_03_storage import CommercialIntentPrediction, LanguagePredictionRecord
from app.schemas.output02_03 import CommercialPrediction, LanguagePrediction
from app.services.output01_storage import Output01StorageService
from app.services.output02_03_storage import AuxiliaryStorageService

db = _shared_db_fixture
MAIN_HEAD = "0014_search_representations"


def setup(db, output):
    service, reg, user, creator, items = seed(db)
    update = {
        "model_version": "fixture-aux-" + output + "-" + uuid4().hex,
        "task": "output02_commercial_intent" if output == "02" else "output03_language",
        "output_schema_version": "output" + output + "_shadow_v1",
        "preprocessing_version": "output01_preprocess_v1"
        if output == "02"
        else "output03_lang_text_v1",
        "metrics": {"validation_status": "not_human_reviewed" if output == "02" else "frozen_v1"},
        "unavailable_label_ids": [],
    }
    aux = reg.model_copy(update=update)
    service.register_model(aux)
    return service, reg, aux, user, creator, items


def language(reg, item, index=0):
    return LanguagePrediction(
        content_item_id=str(item),
        input_index=index,
        status="completed",
        language_group="hindi",
        script="Devanagari",
        iso_languages=["hi"],
        label_source="RULE",
        rule_name="fixture",
        model_version=reg.model_version,
        preprocessing_version=reg.preprocessing_version,
        output_schema_version=reg.output_schema_version,
        evidence={"script_shares": {"Devanagari": 1.0}},
    )


def commercial(reg, item, index=0):
    return CommercialPrediction(
        content_item_id=str(item),
        input_index=index,
        status="completed",
        commercial_intent="self_promotion",
        confidence_band="medium",
        score=0.7,
        decided_by="MODEL",
        organic_or_sponsored_candidate="UNKNOWN",
        needs_review=True,
        model_version=reg.model_version,
        preprocessing_version=reg.preprocessing_version,
        output_schema_version=reg.output_schema_version,
        probabilities={
            "brand_sponsored": 0.1,
            "affiliate_marketplace": 0.1,
            "self_promotion": 0.7,
            "organic": 0.1,
        },
        evidence={"never": "stored"},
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
    assert p.language_group_id == "hindi" and p.iso_codes == ["hi"]
    assert p.input_sha256 == hash_bytes(h) and p.model.model_version == reg.model_version
    assert p.evidence == {"script_shares": {"Devanagari": 1.0}}
    label = service.append_human(
        {
            "content_item_id": item,
            "prediction_id": p.id,
            "input_hash": h,
            "head": "language_group",
            "label_value": "hinglish",
            "labelled_by": user,
        }
    )
    assert (label.prediction_table, label.prediction_id) == ("output03", p.id)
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
                "label_value": "hindi",
                "labelled_by": user,
            }
        )
    with pytest.raises(ValueError):  # display names are not accepted as labels
        service.append_human(
            {
                "content_item_id": item,
                "prediction_id": p.id,
                "input_hash": h,
                "head": "language_group",
                "label_value": "Hindi",
                "labelled_by": user,
                "supersedes_id": label.id,
            }
        )
    with pytest.raises(DBAPIError, match="append-only"), session.begin_nested():
        session.execute(sa.update(LanguagePredictionRecord).values(language_group_id="english"))
    research_migrations.downgrade(c)
    with pytest.raises(DBAPIError, match="Refusing to discard"), c.begin_nested():
        command.downgrade(cfg, MAIN_HEAD)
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


def test_commercial_dependencies_activation_and_mapping(db):
    session, c, _ = db
    old, oldreg, reg, user, _, items = setup(db, "02")
    item = items[0]
    old.persist_batch(oldreg.model_version, [storage(oldreg, item)])
    service = AuxiliaryStorageService(session)
    h = source_input_hash("fixture " + str(item), {})
    p = service.repo.dependencies([item], oldreg.model_version)[(item, h)]
    assert service.persist("02", [commercial(reg, item)], {item: h}, {item: p})["inserted"] == 1
    saved = session.scalar(sa.select(CommercialIntentPrediction))
    assert saved.sponsored_candidate == "UNKNOWN"
    assert saved.commercial_intent_id == "self_promotion"
    assert saved.dependency_prediction_id == p.id
    # Approved: only the four class probabilities are kept from the payload.
    assert saved.evidence == {
        "probabilities": {
            "brand_sponsored": 0.1,
            "affiliate_marketplace": 0.1,
            "self_promotion": 0.7,
            "organic": 0.1,
        }
    }
    with pytest.raises(ValueError, match="activation refused"):
        Output01StorageService(session).activate_model(
            reg.model_version, approved_by=user, validation_report_uri=REPORT
        )
    assert service.repo.model(reg.model_version).status == "candidate"
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(
            sa.update(ContentModelVersion)
            .where(ContentModelVersion.model_version == reg.model_version)
            .values(status="active", approved_at=sa.func.now(), validation_report_uri=REPORT)
        )
    label = service.append_human(
        {
            "content_item_id": item,
            "prediction_id": saved.id,
            "input_hash": h,
            "head": "commercial_intent",
            "label_value": "organic",
            "labelled_by": user,
        }
    )
    assert (label.prediction_table, label.prediction_id) == ("output02", saved.id)
    with pytest.raises(DBAPIError, match="append-only"), session.begin_nested():
        session.execute(sa.delete(CommercialIntentPrediction))
    assert (
        c.scalar(
            sa.text("SELECT organic_or_sponsored FROM creator_content_items WHERE id=:id"),
            {"id": item},
        )
        == "UNKNOWN"
    )


def test_commercial_rejects_stale_dependency_wrong_task_and_bad_terms(db):
    session, _, _ = db
    old, oldreg, reg, user, _, items = setup(db, "02")
    old.persist_batch(oldreg.model_version, [storage(oldreg, items[0])])
    service = AuxiliaryStorageService(session)
    h = source_input_hash("fixture " + str(items[0]), {})
    p = service.repo.dependencies([items[0]], oldreg.model_version)[(items[0], h)]
    other = items[1]
    other_hash = source_input_hash("fixture " + str(other), {})
    with pytest.raises(ValueError, match="dependency revision"):
        service.persist("02", [commercial(reg, other)], {other: other_hash}, {other: p})
    base = {
        "content_item_id": other,
        "input_sha256": hash_bytes(other_hash),
        "input_index": 0,
        "needs_review": False,
    }
    # A commercial model's row in the language table: the task trigger refuses it.
    with pytest.raises(DBAPIError), session.begin_nested():
        session.execute(
            sa.insert(LanguagePredictionRecord).values(
                id=uuid4(),
                model_version_id=service.repo.model_id(reg.model_version),
                status="failed",
                error_code="fixture",
                **base,
            )
        )
    # A completed commercial row needs its Output01 dependency.
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(
            sa.insert(CommercialIntentPrediction).values(
                id=uuid4(),
                model_version_id=service.repo.model_id(reg.model_version),
                status="completed",
                commercial_intent_id="organic",
                **base,
            )
        )
    # Labels outside the taxonomy are refused (taxonomy trigger, then the check constraint).
    with pytest.raises(DBAPIError, match="taxonomy"), session.begin_nested():
        session.execute(
            sa.insert(CommercialIntentPrediction).values(
                id=uuid4(),
                model_version_id=service.repo.model_id(reg.model_version),
                status="completed",
                commercial_intent_id="Organic",
                dependency_prediction_id=p.id,
                **base,
            )
        )
    # A human label pointing at a prediction of another post is refused by the trigger.
    with pytest.raises(DBAPIError), session.begin_nested():
        session.execute(
            sa.insert(ContentItemHumanLabel).values(
                id=uuid4(),
                content_item_id=other,
                prediction_table="output01",
                prediction_id=p.id,
                input_sha256=hash_bytes(other_hash),
                head="category",
                label_value="travel",
                labelled_by=user,
                source="manual",
            )
        )
