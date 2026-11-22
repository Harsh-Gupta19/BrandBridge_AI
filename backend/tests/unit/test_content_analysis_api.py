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
    assert client(db, owner).get(f"/creators/{profile.id}/content-analysis").json() == {
        "creator_id": str(profile.id), "status": "pending", "is_stale": False,
        "stale_reasons": [], "usable_for_matching": False, "models": [], "summary": None,
        "run": None}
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
