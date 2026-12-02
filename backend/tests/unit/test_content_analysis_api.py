"""GET /creators/{id}/content-analysis on SQLite with the stub worker (no model is loaded)."""

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1.endpoints import creators as endpoints
from app.core import taxonomy
from app.core.output01_inputs import source_input_hash
from app.database.session import get_db
from app.models.creator_content_item import CreatorContentItem
from app.models.enums import Platform, UserRole
from app.models.user import User
from app.services.content_signals import ContentSignalsService
from app.services.content_storage import ContentStorageService
from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01, ContentWorker
from app.services.creator_content_analysis import CreatorContentAnalysisService
from tests.support.content_db import creator, register, user
from tests.support.content_worker_stubs import StubRuntimes

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture
def db(content_db):
    return content_db


def client(db, signed_in=None, *, enabled=True):
    api = FastAPI()
    api.include_router(endpoints.router)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[endpoints.get_content_analysis_service] = (
        lambda: CreatorContentAnalysisService(db, SimpleNamespace(content_analysis_enabled=enabled)))
    if signed_in is not None:
        api.dependency_overrides[get_current_user] = lambda: signed_in
    return TestClient(api)


def analysed(db, captions=("Paneer tikka at home",) * 3 + ("Morning yoga flow",)):
    models = register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, items = creator(db, list(captions))
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    owner = db.get(User, profile.user_id)
    return models, profile, items, owner


def test_owner_gets_the_summary_marked_as_a_candidate_preview(db):
    models, profile, _, owner = analysed(db)
    body = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()
    assert body["status"] == "ready" and body["is_stale"] is False
    assert body["usable_for_matching"] is False
    assert {m["output_type"]: m["status"] for m in body["models"]} == {
        OUTPUT01: "candidate", COMMERCIAL: "candidate", LANGUAGE: "candidate"}
    summary = body["summary"]
    assert summary["posts"]["completed"] == 4
    assert summary["category_shares"] == {"food_and_cooking": 0.75, "health_and_wellness": 0.25}
    assert summary["content_areas"] == ["food_and_cooking"]
    assert summary["language_shares"] == {"english": 1.0}
    assert summary["commercial_shares"] == {"organic": 1.0}
    assert summary["sponsored_share"] == 0.0 and summary["sufficient_support"] is False
    assert "input_digest" not in summary and summary["computed_at"]


def test_the_summary_carries_the_intent_and_editorial_format_mixes(db):
    models, profile, _, owner = analysed(db)
    summary = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()["summary"]
    assert summary["intent_shares"] == {"teach": 1.0} and summary["intent_posts"] == 4
    assert summary["format_shares"] == {"tutorial_and_how_to": 1.0}  # every analysed post has it
    # a summary stored before these were summarised says "absent" (null), not "empty"
    stored = dict(profile.content_analysis or {})
    old = {k: v for k, v in stored["output01"].items()
           if k not in ("format_shares", "intent_shares", "intent_posts")}
    from sqlalchemy.orm.attributes import flag_modified
    profile.content_analysis = {**stored, "output01": old}
    flag_modified(profile, "content_analysis")
    db.commit()
    body = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()["summary"]
    assert body["format_shares"] is None and body["intent_shares"] is None and body["intent_posts"] is None
    assert body["subcategory_shares"] and body["top_subject_tags"]  # the rest is untouched


def test_other_user_is_refused_and_signed_out_is_401(db):
    _, profile, _, _ = analysed(db)
    stranger = user(db, UserRole.CREATOR)
    db.commit()
    assert client(db, stranger).get(f"/creators/{profile.id}/content-analysis").status_code == 403
    assert client(db).get(f"/creators/{profile.id}/content-analysis").status_code == 401
    brand = user(db, UserRole.BRAND)
    db.commit()
    assert client(db, brand).get(f"/creators/{profile.id}/content-analysis").status_code == 403
    assert client(db, stranger).get(f"/creators/{uuid4()}/content-analysis").status_code == 404


def test_a_correction_not_yet_in_the_summary_makes_it_stale(db):
    models, profile, items, owner = analysed(db)
    reviewer = user(db, UserRole.CREATOR)
    store = ContentStorageService(db, taxonomy_ids=lambda kind: set(taxonomy.ids(kind)))
    store.record_label(content_item_id=items[0].id, creator_id=profile.id, field="CATEGORY",
                       value="health_and_wellness", input_hash=source_input_hash(
                           items[0].caption, items[0].metrics_json),
                       source="REVIEWER", labelled_by=reviewer.id)
    db.commit()
    body = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()
    assert body["status"] == "stale" and body["is_stale"] is True
    assert body["stale_reasons"] == ["correction_not_applied"]
    assert body["summary"]["category_shares"]["food_and_cooking"] == 0.75  # last summary shown
    ContentSignalsService(db, model_ids=[m.id for m in models.values()]).refresh_creator(
        profile.id)
    body = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()
    assert body["status"] == "ready" and body["stale_reasons"] == []
    assert body["summary"]["category_shares"] == {"food_and_cooking": 0.5,
                                                  "health_and_wellness": 0.5}


def test_an_edited_caption_is_stale_until_the_worker_reprocesses_it(db):
    models, profile, items, owner = analysed(db)
    items[0].caption = "Morning yoga flow, edited"
    db.commit()
    body = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()
    assert body["status"] == "stale" and body["stale_reasons"] == ["waiting_for_reprocessing"]
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    body = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()
    assert body["status"] == "ready" and body["stale_reasons"] == []
    assert body["summary"]["category_shares"] == {"food_and_cooking": 0.5,
                                                  "health_and_wellness": 0.5}


def test_a_new_post_is_stale_but_a_post_outside_output01_platforms_is_not(db):
    models, profile, items, owner = analysed(db)
    db.add(CreatorContentItem(id=uuid4(), creator_id=profile.id,
                              social_account_id=items[0].social_account_id,
                              caption="Fresh paneer post", data_provenance="CREATOR_PROVIDED"))
    db.commit()
    body = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()
    assert body["stale_reasons"] == ["new_posts"]
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    assert client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()[
        "stale_reasons"] == []
    # A Bluesky creator never gets Output01 rows: their posts are not "new" forever.
    bluesky, _ = creator(db, ["Bluesky post about paneer"], platform=Platform.BLUESKY)
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    body = client(db, db.get(User, bluesky.user_id)).get(
        f"/creators/{bluesky.id}/content-analysis").json()
    assert body["status"] == "ready" and body["stale_reasons"] == []
    assert body["summary"]["posts"]["completed"] == 0


def test_stale_reasons_combine(db):
    models, profile, items, owner = analysed(db)
    items[0].caption = "Edited caption"
    db.add(CreatorContentItem(id=uuid4(), creator_id=profile.id,
                              social_account_id=items[0].social_account_id,
                              caption="Another new post", data_provenance="CREATOR_PROVIDED"))
    db.commit()
    reasons = ContentSignalsService(db, model_ids=[m.id for m in models.values()]).stale_reasons(
        profile.id)
    assert reasons == ["new_posts", "waiting_for_reprocessing"]


def test_pending_disabled_and_active_models(db):
    profile, _ = creator(db, ["Paneer tikka at home"])
    owner = db.get(User, profile.user_id)
    pending = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()
    # the top posts show before any model has read them
    assert [p["caption"] for p in pending.pop("top_posts")] == ["Paneer tikka at home"]
    assert pending == {
        "creator_id": str(profile.id), "status": "pending", "is_stale": False,
        "stale_reasons": [], "usable_for_matching": False, "models": [], "summary": None,
        "run": None,
        "edits": {"added_categories": [], "removed_categories": []}}
    assert client(db, owner, enabled=False).get(
        f"/creators/{profile.id}/content-analysis").json()["status"] == "disabled"
    models, analysed_profile, _, analysed_owner = analysed(db)
    for model in models.values():
        model.status, model.is_active = "active", True
        model.approved_at = model.activated_at = datetime.now(UTC)
        model.validation_report_uri = "reports/stub.md"
    db.commit()
    body = client(db, analysed_owner).get(
        f"/creators/{analysed_profile.id}/content-analysis").json()
    assert body["usable_for_matching"] is True
    assert {m["status"] for m in body["models"]} == {"active"}


def test_unanalysed_creator_is_pending_and_only_a_changed_digest_is_stale(db):
    models, _, _, _ = analysed(db)
    profile, items = creator(db, ["Paneer tikka at home"] * 3)
    owner = db.get(User, profile.user_id)
    url = f"/creators/{profile.id}/content-analysis"
    # An empty summary written before any model ran for this creator (the old refresh-summaries
    # behaviour) is pending, not "stale / new_posts".
    profile.content_analysis = {"output01": {
        "model_versions": {t: str(m.id) for t, m in models.items()},
        "posts": {"total": 3, "completed": 0, "gated": 0, "failed": 0, "pending": 3}}}
    db.commit()
    body = client(db, owner).get(url).json()
    assert (body["status"], body["stale_reasons"], body["summary"]) == ("pending", [], None)
    # Refreshing it changes nothing either: no predictions, no summary written.
    service = ContentSignalsService(db, model_ids=[m.id for m in models.values()])
    profile.content_analysis = {}
    db.commit()
    assert service.refresh_creator(profile.id)["status"] == "no_predictions"
    db.refresh(profile)
    assert "output01" not in profile.content_analysis
    assert client(db, owner).get(url).json()["status"] == "pending"
    # Analysed: ready; then a correction changes the digest: stale.
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run([profile.id])
    assert client(db, owner).get(url).json()["status"] == "ready"
    ContentStorageService(db, taxonomy_ids=lambda kind: set(taxonomy.ids(kind))).record_label(
        content_item_id=items[0].id, creator_id=profile.id, field="CATEGORY",
        value="health_and_wellness",
        input_hash=source_input_hash(items[0].caption, items[0].metrics_json),
        source="REVIEWER", labelled_by=owner.id)
    db.commit()
    body = client(db, owner).get(url).json()
    assert (body["status"], body["stale_reasons"]) == ("stale", ["correction_not_applied"])


def test_route_module_loads_no_model_package():
    script = """import builtins
original=builtins.__import__
def guarded(name,*a,**kw):
    if name.split('.')[0] in {'torch','transformers','sklearn','pyarrow','experiments'}:raise AssertionError('ML import: '+name)
    return original(name,*a,**kw)
builtins.__import__=guarded
import app.api.v1.endpoints.creators, app.services.creator_content_analysis
"""
    result = subprocess.run([sys.executable, "-c", script], cwd=BACKEND, capture_output=True,
                            text=True)
    assert result.returncode == 0, result.stderr


def _other_category():
    return sorted(taxonomy.ids("category") - {"food_and_cooking", "health_and_wellness",
                                               "unclear"})[0]


def test_the_creator_adds_and_removes_categories_and_topics(db):
    _, profile, _, owner = analysed(db)
    new = _other_category()
    api = client(db, owner)
    body = api.put(f"/creators/{profile.id}/content-analysis/edits", json={
        "added_categories": [new], "removed_categories": ["health_and_wellness"]}).json()
    summary = body["summary"]
    assert summary["category_shares"] == {"food_and_cooking": 0.95, new: 0.05}
    assert summary["content_areas"] == ["food_and_cooking", new]
    assert summary["category_sources"][new] == "creator" and summary["human_edited"] is True
    assert body["edits"]["removed_categories"] == ["health_and_wellness"]
    # the stored model summary is untouched; a later read applies the edits again
    db.refresh(profile)
    assert profile.content_analysis["output01"]["category_shares"]["health_and_wellness"] == 0.25
    again = api.get(f"/creators/{profile.id}/content-analysis").json()
    assert again["summary"]["category_shares"] == summary["category_shares"]
    # saving an empty set undoes everything
    undone = api.put(f"/creators/{profile.id}/content-analysis/edits", json={}).json()
    assert undone["summary"]["category_shares"] == {"food_and_cooking": 0.75,
                                                    "health_and_wellness": 0.25}


def test_edits_are_checked_against_the_taxonomy_and_the_owner(db):
    _, profile, _, owner = analysed(db)
    url = f"/creators/{profile.id}/content-analysis/edits"
    assert client(db, owner).put(url, json={"added_categories": ["not_a_category"]}
                                 ).status_code == 422
    assert client(db, owner).put(url, json={"added_categories": ["unclear"]}).status_code == 422
    assert client(db, owner).put(url, json={"added_topics": ["anything"]}
                                 ).status_code == 422  # topics are edited on the profile now
    assert client(db, owner).put(url, json={"added_categories": ["food_and_cooking"],
                                            "removed_categories": ["food_and_cooking"]}
                                 ).status_code == 422
    stranger = user(db, UserRole.CREATOR)
    db.commit()
    assert client(db, stranger).put(url, json={}).status_code == 403


def test_edits_survive_a_new_summary_from_the_worker(db):
    models, profile, items, owner = analysed(db)
    api = client(db, owner)
    api.put(f"/creators/{profile.id}/content-analysis/edits",
            json={"removed_categories": ["health_and_wellness"]})
    db.add(CreatorContentItem(id=uuid4(), creator_id=profile.id,
                              social_account_id=items[0].social_account_id,
                              caption="Morning yoga flow again", data_provenance="CREATOR_PROVIDED"))
    db.commit()
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    body = api.get(f"/creators/{profile.id}/content-analysis").json()
    assert body["summary"]["posts"]["completed"] == 5
    assert body["summary"]["category_shares"] == {"food_and_cooking": 1.0}
    assert body["edits"]["removed_categories"] == ["health_and_wellness"]


def test_the_top_three_posts_by_views_then_likes(db):
    _, profile, items, owner = analysed(db)
    for item, views, likes in zip(items, (None, 500, 20, None), (90, 1, 5, 3), strict=True):
        item.view_count, item.like_count = views, likes
    db.commit()
    body = client(db, owner).get(f"/creators/{profile.id}/content-analysis").json()
    assert [p["id"] for p in body["top_posts"]] == [str(items[1].id), str(items[2].id),
                                                   str(items[0].id)]
    assert body["top_posts"][0]["view_count"] == 500


def test_a_model_run_fills_what_you_create_about_and_your_topics(db):
    _, profile, _, owner = analysed(db)
    db.refresh(profile)
    summary = profile.content_analysis["output01"]
    assert profile.categories == summary["content_areas"] == ["food_and_cooking"]
    assert len(profile.content_topics) == len(summary["top_subject_tags"])
    assert profile.content_analysis["autofill"]["source"] == "models"


def test_a_category_added_on_the_graph_shows_in_what_you_create_about(db):
    _, profile, _, owner = analysed(db)
    new = _other_category()
    api = client(db, owner)
    api.put(f"/creators/{profile.id}/content-analysis/edits", json={"added_categories": [new]})
    db.refresh(profile)
    assert profile.categories == ["food_and_cooking", new]
    api.put(f"/creators/{profile.id}/content-analysis/edits", json={})  # removed again
    db.refresh(profile)
    assert profile.categories == ["food_and_cooking"]


def test_the_imported_split_creators_keep_their_stated_fields(db):
    models = register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, _ = creator(db, ["Paneer tikka at home"] * 3)
    profile.ml_split, profile.ml_split_assigned_at = "train", datetime.now(UTC)
    profile.categories, profile.content_topics = ["travel"], ["as imported"]
    db.commit()
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    db.refresh(profile)
    assert profile.categories == ["travel"] and profile.content_topics == ["as imported"]


def test_a_listed_split_test_creator_is_filled_and_its_hashtags_replaced(db, monkeypatch):
    from app.core.config import get_settings

    models = register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, _ = creator(db, ["Paneer tikka at home #homecooking"] * 3)
    owner = db.get(User, profile.user_id)
    profile.ml_split, profile.ml_split_assigned_at = "train", datetime.now(UTC)
    profile.content_topics = ["#homecooking", "home"]  # "home": the stub posts' stored hashtag
    db.commit()
    monkeypatch.setattr(get_settings(), "content_autofill_split_emails", owner.email.upper())
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    db.refresh(profile)
    summary = profile.content_analysis["output01"]
    assert profile.categories == summary["content_areas"]
    assert "#homecooking" not in profile.content_topics and "home" not in profile.content_topics
    assert len(profile.content_topics) == len(summary["top_subject_tags"])
