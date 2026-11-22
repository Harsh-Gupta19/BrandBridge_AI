"""Content-intelligence worker with stubbed Output01/02/03 runtimes on in-memory SQLite.

Covers the stored-row mapping, idempotent reruns, the Output02 -> Output01 dependency link,
FAILED rows, the edited-caption swap, vector storage and the per-creator summary refresh.
"""

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.output01_inputs import source_input_hash
from app.models.content_intelligence import ContentItemEmbedding, ContentItemPrediction
from app.models.enums import Platform
from app.services.content_signals import ContentSignalsService, usable_for_matching
from app.services.content_worker import (
    COMMERCIAL,
    LANGUAGE,
    OUTPUT01,
    ContentWorker,
    map_commercial,
    map_language,
    map_output01,
)
from tests.support.content_db import creator, register
from tests.support.content_worker_stubs import VERSIONS, StubRuntimes

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture
def db(content_db):
    return content_db


def current(db, output_type=None):
    stmt = select(ContentItemPrediction).where(ContentItemPrediction.is_current.is_(True))
    if output_type:
        stmt = stmt.where(ContentItemPrediction.output_type == output_type)
    return list(db.scalars(stmt))


def worker(db, runtimes, **kw):
    kw.setdefault("store_vectors", True)
    return ContentWorker(db, runtimes, **kw)


# ---- mapping ----------------------------------------------------------------------------------

def test_mapping_uses_taxonomy_ids_and_the_agreed_result_keys():
    rt = StubRuntimes()
    records = [{"content_item_id": "a", "caption": "Paneer at home", "platform": "instagram",
                "stored_hashtags": None},
               {"content_item_id": "b", "caption": "GATE", "platform": "instagram",
                "stored_hashtags": None},
               {"content_item_id": "c", "caption": "FAIL", "platform": "youtube",
                "stored_hashtags": None}]
    done, gated, failed = (map_output01(r) for r in rt.o1.predict_batch(records))
    assert (done["status"], done["label"], done["sublabel"], done["decided_by"]) == (
        "COMPLETED", "food_and_cooking", "food_and_cooking__recipes", "MODEL")
    assert set(done["result"]) == {
        "category_top3", "subcategory_score", "subject_tags", "editorial_formats", "intent",
        "head_execution_status", "truncated", "original_token_count", "review_flags"}
    assert done["result"]["subject_tags"] == [{"id": "paneer", "score": 0.7}]
    assert done["result"]["intent"] == {"id": "teach", "score": 0.66}
    assert len(done["result"]["editorial_formats"]) <= 2
    assert (gated["status"], gated["label"], gated["label_score"]) == ("GATED", "unclear", None)
    assert (failed["status"], failed["label"], failed["error_code"]) == (
        "FAILED", None, "embedding_failed")
    commercial = map_commercial(rt.aux["02"].predict_batch(
        [{"input_index": 0, "content_item_id": "a", "caption": "sponsored post"}])[0])
    assert commercial["label"] == "brand_sponsored" and commercial["decided_by"] == "MODEL"
    assert set(commercial["result"]) == {"confidence_band", "sponsored_candidate", "needs_review",
                                         "probabilities"}
    assert commercial["result"]["sponsored_candidate"] == "SPONSORED"
    language = map_language(rt.aux["03"].predict_batch(
        [{"input_index": 0, "content_item_id": "a", "caption": "hello"}])[0])
    assert (language["label"], language["sublabel"], language["decided_by"]) == (
        "english", "Latin", "MODEL")
    assert set(language["result"]) == {"iso_codes", "label_source", "script_shares",
                                       "review_reason"}


# ---- run --------------------------------------------------------------------------------------

def test_run_stores_all_outputs_links_output02_to_output01_and_keeps_query_vectors(db):
    models = register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, items = creator(db, ["Paneer tikka at home", "Morning yoga flow", "sponsored GATE"])
    rt = StubRuntimes()
    report = worker(db, rt).run()
    assert report["creators"] == 1 and not report["skipped_outputs"]
    assert db.info["locks"] == ["hold", "release"]
    o1 = {r.content_item_id: r for r in current(db, OUTPUT01)}
    assert {r.label for r in o1.values()} == {"food_and_cooking", "health_and_wellness", "unclear"}
    assert o1[items[0].id].input_hash == source_input_hash(items[0].caption,
                                                           items[0].metrics_json)
    assert all(r.taxonomy_version == "1.1-draft" for r in o1.values())
    commercial = current(db, COMMERCIAL)
    assert len(commercial) == 3
    assert all(r.dependency_prediction_id == o1[r.content_item_id].id for r in commercial)
    # The two completed Output01 posts handed their exact vector to Output02 in the same run.
    sent = {r["content_item_id"]: r for call in rt.aux["02"].calls for r in call}
    assert "embedding" in sent[str(items[0].id)] and "embedding" not in sent[str(items[2].id)]
    assert report["counts"][COMMERCIAL]["vector_from_run"] == 2
    vectors = list(db.scalars(select(ContentItemEmbedding)))
    assert {(v.embedding_role, v.model_version_id) for v in vectors} == {
        ("query", models[OUTPUT01].id)}
    assert len(vectors) == 2
    assert {r.label for r in current(db, LANGUAGE)} == {"english"}
    # Summaries follow the active models by default; none is active, so nothing is written
    # (an empty summary would read as "analysed"). With the run's models it is written.
    assert report["summaries"] == {"no_predictions": 1}
    db.refresh(profile)
    assert "output01" not in (profile.content_analysis or {})
    again = worker(db, rt, summary_model_ids=[m.id for m in models.values()]).run()
    assert again["summaries"] == {"refreshed": 1}
    db.refresh(profile)
    assert "output01" in profile.content_analysis


def test_rerun_repeats_nothing_and_loads_no_model(db):
    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    creator(db, ["Paneer tikka at home", "Morning yoga flow"])
    worker(db, StubRuntimes()).run()
    before = len(list(db.scalars(select(ContentItemPrediction))))
    rt = StubRuntimes()
    report = worker(db, rt).run()
    assert rt.loaded == {} and rt.o1.calls == []
    assert len(list(db.scalars(select(ContentItemPrediction)))) == before
    assert report["counts"][OUTPUT01] == {}


def test_failed_rows_are_stored_and_retried_only_on_request(db):
    register(db, OUTPUT01, LANGUAGE)
    _, items = creator(db, ["FAIL this one", "Paneer tikka at home"])
    worker(db, StubRuntimes()).run()
    failed = [r for r in current(db) if r.status == "FAILED"]
    assert {(r.output_type, r.error_code) for r in failed} == {
        (OUTPUT01, "embedding_failed"), (LANGUAGE, "stub_failure")}
    assert all(r.input_hash and r.label is None for r in failed)
    rt = StubRuntimes()
    worker(db, rt).run()
    assert rt.o1.calls == []
    worker(db, rt, retry_failed=True).run()
    assert [r["content_item_id"] for r in rt.o1.calls[0]] == [str(items[0].id)]


def test_edited_caption_retires_old_rows_and_relinks_the_dependency(db):
    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    _, items = creator(db, ["Paneer tikka at home", "Morning yoga flow"])
    worker(db, StubRuntimes()).run()
    old = {(r.output_type, r.content_item_id): r.id for r in current(db)}
    items[0].caption = "Morning yoga flow, now sponsored"
    db.commit()
    rt = StubRuntimes()
    worker(db, rt).run()
    assert [r["content_item_id"] for r in rt.o1.calls[0]] == [str(items[0].id)]
    o1 = {r.content_item_id: r for r in current(db, OUTPUT01)}
    assert o1[items[0].id].label == "health_and_wellness"
    assert o1[items[0].id].id != old[(OUTPUT01, items[0].id)]
    assert o1[items[1].id].id == old[(OUTPUT01, items[1].id)]
    retired = db.get(ContentItemPrediction, old[(OUTPUT01, items[0].id)])
    assert retired.is_current is False
    edited = next(r for r in current(db, COMMERCIAL) if r.content_item_id == items[0].id)
    assert edited.label == "brand_sponsored"
    assert edited.dependency_prediction_id == o1[items[0].id].id
    vectors = [v for v in db.scalars(select(ContentItemEmbedding))
               if v.content_item_id == items[0].id]
    assert sorted(v.is_current for v in vectors) == [False, True]


def test_without_stored_vectors_a_later_output02_run_reencodes(db):
    register(db, OUTPUT01)
    creator(db, ["Paneer tikka at home"])
    worker(db, StubRuntimes(), store_vectors=False).run()
    assert list(db.scalars(select(ContentItemEmbedding))) == []
    register(db, COMMERCIAL)
    rt = StubRuntimes()
    report = worker(db, rt, store_vectors=False).run()
    assert report["counts"][COMMERCIAL]["vector_reencoded"] == 1
    assert rt.o1.calls == []  # only the encoder ran, not the Output01 heads
    assert len(current(db, COMMERCIAL)) == 1


def test_stored_query_vector_is_reused_for_a_later_output02_run(db):
    register(db, OUTPUT01)
    creator(db, ["Paneer tikka at home"])
    worker(db, StubRuntimes()).run()
    register(db, COMMERCIAL)
    rt = StubRuntimes()
    report = worker(db, rt).run()
    assert report["counts"][COMMERCIAL]["vector_from_store"] == 1
    assert rt.loaded["01"] == 0


def test_models_must_match_the_staged_runtime_and_output02_needs_output01(db):
    register(db, OUTPUT01, LANGUAGE, **{OUTPUT01: VERSIONS[OUTPUT01].replace("d" * 64, "9" * 64)})
    register(db, COMMERCIAL)
    creator(db, ["Paneer tikka at home"])
    report = worker(db, StubRuntimes()).run()
    assert report["skipped_outputs"] == {OUTPUT01: "model_not_registered",
                                         COMMERCIAL: "needs_output01_model"}
    assert {r.output_type for r in current(db)} == {LANGUAGE}


def test_posts_outside_output01_platforms_still_get_a_language_row(db):
    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    creator(db, ["Paneer tikka at home"], platform=Platform.BLUESKY)
    report = worker(db, StubRuntimes()).run()
    assert report["counts"][OUTPUT01]["skipped_platform"] == 1
    assert report["counts"][COMMERCIAL]["missing_output01"] == 1
    assert {r.output_type for r in current(db)} == {LANGUAGE}


def test_summary_refresh_runs_after_each_creator_with_the_run_models(db):
    models = register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    first, _ = creator(db, ["Paneer tikka at home"] * 3)
    second, _ = creator(db, ["Morning yoga flow"] * 2)
    report = worker(db, StubRuntimes(),
                    summary_model_ids=[m.id for m in models.values()]).run()
    assert report["creators"] == 2 and report["summaries"] == {"refreshed": 2}
    db.refresh(first)
    db.refresh(second)
    assert first.content_analysis["output01"]["category_shares"] == {"food_and_cooking": 1.0}
    assert second.content_analysis["output01"]["category_shares"] == {"health_and_wellness": 1.0}
    assert worker(db, StubRuntimes(), summary_model_ids=[m.id for m in models.values()]).run()[
        "summaries"] == {"unchanged": 2}


def test_usable_for_matching_needs_every_recorded_model_active():
    a, b = str(uuid4()), str(uuid4())
    summary = {"model_versions": {OUTPUT01: a, LANGUAGE: b}}
    assert usable_for_matching(summary, {a, b})
    assert not usable_for_matching(summary, {a})
    assert not usable_for_matching({"model_versions": {}}, {a, b})
    assert not usable_for_matching(None, {a, b})
    assert usable_for_matching({"model_versions": {OUTPUT01: a, COMMERCIAL: None}}, {a})


def test_matching_ignores_summaries_from_candidate_models(db):
    models = register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, _ = creator(db, ["Paneer tikka at home"] * 3)
    worker(db, StubRuntimes(), summary_model_ids=[m.id for m in models.values()]).run()
    db.refresh(profile)
    assert profile.content_analysis["output01"]["category_shares"]  # shown on the creator card
    signals = ContentSignalsService(db)
    assert signals.matching_summary(profile.id) is None  # all candidates

    def activate(model):
        model.status, model.is_active = "active", True
        model.approved_at = model.activated_at = datetime.now(UTC)
        model.validation_report_uri = "reports/stub.md"

    activate(models[OUTPUT01])
    activate(models[LANGUAGE])
    db.commit()
    assert signals.matching_summary(profile.id) is None  # Output02 still a candidate
    models[COMMERCIAL].metrics = {"validation_status": "human_reviewed"}
    activate(models[COMMERCIAL])
    db.commit()
    assert signals.matching_summary(profile.id) == profile.content_analysis["output01"]


def test_importing_the_worker_loads_no_ml_package():
    script = """import builtins
original=builtins.__import__
def guarded(name,*a,**kw):
    if name.split('.')[0] in {'torch','transformers','sklearn','pyarrow','experiments'}:raise AssertionError('ML import: '+name)
    return original(name,*a,**kw)
builtins.__import__=guarded
import app.services.content_worker
"""
    result = subprocess.run([sys.executable, "-c", script], cwd=BACKEND, capture_output=True,
                            text=True)
    assert result.returncode == 0, result.stderr
