"""Shadow persistence, dependencies and resume on the disposable schema only."""

from uuid import UUID

import sqlalchemy as sa
from test_output01_storage import db as _shared_fixture
from test_output01_storage import product_db as _product_fixture
from test_output01_storage import storage
from test_output02_03_storage import commercial, language, setup

from app.ml.inference.output02_03_assets import version
from app.models.creator_content_item import CreatorContentItem
from app.models.output02_03_storage import LanguagePredictionRecord
from app.services import content_vectors
from app.services.output01_shadow import ScopePolicy
from app.services.output02_03_shadow import classify_batch

db = _shared_fixture
product_db = _product_fixture


def test_language_idempotent_changed_input_and_exclusions(db):
    session, _, _ = db
    old, _, reg, _, creator, items = setup(db, "03")
    reg = reg.model_copy(update={"model_version": version("03")})
    old.register_model(reg)
    rows = list(session.scalars(sa.select(CreatorContentItem).order_by(CreatorContentItem.id)))
    denied = rows[0].id
    policy = ScopePolicy(
        {"allowed_creator_ids": [str(creator)], "excluded_post_ids": [str(denied)]}
    )
    calls = []

    class Runtime:
        def predict_batch(self, records):
            calls.append(len(records))
            return [language(reg, UUID(r["content_item_id"]), r["input_index"]) for r in records]

    def factory(_):
        return Runtime()
    first = classify_batch(
        session, rows, {}, "03", reg.model_version, policy, runtime_factory=factory
    )
    assert first["processed"] == 11 and first["scope_excluded"] == 1
    second = classify_batch(
        session, rows, {}, "03", reg.model_version, policy, runtime_factory=factory
    )
    assert second["same_hash_skipped"] == 11 and calls == [11]
    rows[1].caption = "changed input"
    session.commit()
    third = classify_batch(
        session, rows, {}, "03", reg.model_version, policy, runtime_factory=factory
    )
    assert third["processed"] == 1 and calls == [11, 1]
    assert session.scalar(sa.select(sa.func.count()).select_from(LanguagePredictionRecord)) == 12


def _commercial_case(db):
    session, _, _ = db
    content_vectors.clear()
    old, oldreg, reg, _, creator, items = setup(db, "02")
    reg = reg.model_copy(update={"model_version": version("02")})
    old.register_model(reg)
    rows = list(session.scalars(sa.select(CreatorContentItem).order_by(CreatorContentItem.id)))
    policy = ScopePolicy({"allowed_creator_ids": [str(creator)], "excluded_post_ids": []})
    calls = []

    class Runtime:
        def predict_batch(self, records):
            calls.append(len(records))
            assert all(
                len(r["embedding"]) == 384 and r["embedding_model_text_hash"] for r in records
            )
            return [commercial(reg, UUID(r["content_item_id"]), r["input_index"]) for r in records]

    def run():
        return classify_batch(
            session,
            rows,
            {},
            "02",
            reg.model_version,
            policy,
            runtime_factory=lambda _: Runtime(),
            allow_encode=False,
        )

    return session, old, oldreg, items, rows, calls, run


def test_commercial_uses_in_memory_vector_in_product_schema(product_db):
    session, old, oldreg, items, rows, calls, run = _commercial_case(product_db)
    assert run()["missing_current_output01_prediction"] == 12 and not calls
    old.persist_batch(oldreg.model_version, [storage(oldreg, i) for i in items])
    result = run()
    assert result["processed"] == 12 and result["memory_vector_used"] == 12
    rows[0].caption = "a changed caption"
    session.commit()
    result = run()
    assert result["same_hash_skipped"] == 11 and result["missing_current_output01_prediction"] == 1
    assert calls == [12]
    content_vectors.clear()


def test_commercial_falls_back_to_research_vectors_then_refuses_without_any(db):
    session, old, oldreg, items, rows, calls, run = _commercial_case(db)
    old.persist_batch(oldreg.model_version, [storage(oldreg, i) for i in items])
    content_vectors.clear()  # e.g. a later backfill in another process
    result = run()
    assert result["processed"] == 12 and result["research_vector_used"] == 12
    assert calls == [12]


def test_commercial_without_vector_or_encoder_is_counted_not_stored(product_db):
    session, old, oldreg, items, rows, calls, run = _commercial_case(product_db)
    old.persist_batch(oldreg.model_version, [storage(oldreg, i) for i in items])
    content_vectors.clear()
    result = run()
    assert result["missing_current_embedding"] == 12 and not calls
