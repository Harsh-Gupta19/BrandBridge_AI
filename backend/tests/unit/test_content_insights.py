"""B17 Content insights on SQLite with the stub worker (no model is loaded).

GET /creators/me/content-insights, GET /creators/me/content-insights/posts and
POST /creators/me/content-items/{item_id}/topic.
"""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.deps import get_current_user
from app.api.v1.endpoints import creators as endpoints
from app.core.output01_inputs import source_input_hash
from app.database.session import get_db
from app.models.content_intelligence import ContentItemHumanLabel
from app.models.enums import UserRole
from app.models.user import User
from app.services.content_insights import ContentInsightsService
from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01, ContentWorker
from tests.support.content_db import creator, register, user
from tests.support.content_worker_stubs import StubRuntimes

CAPTIONS = (
    "Paneer tikka at home",
    "Paneer butter masala, quick",
    "Paneer bhurji for breakfast",
    "Morning yoga flow, sponsored by MatCo",
    "GATE ✨",
    "FAIL this one",
)
FOOD = "food_and_cooking"
HEALTH = "health_and_wellness"


@pytest.fixture
def db(content_db):
    return content_db


def client(db, signed_in=None, *, enabled=True):
    api = FastAPI()
    api.include_router(endpoints.router)
    settings = SimpleNamespace(content_analysis_enabled=enabled)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[endpoints.get_content_insights_service] = (
        lambda: ContentInsightsService(db, settings))
    if signed_in is not None:
        api.dependency_overrides[get_current_user] = lambda: signed_in
    return TestClient(api)


def analysed(db, captions=CAPTIONS):
    models = register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, items = creator(db, list(captions))
    run_worker(db, models)
    return models, profile, items, db.get(User, profile.user_id)


def run_worker(db, models):
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()


def posts(api, filter_="all", **params):
    return api.get("/creators/me/content-insights/posts", params={"filter": filter_, **params}).json()


def current_labels(db, item_id):
    return list(db.scalars(select(ContentItemHumanLabel).where(
        ContentItemHumanLabel.content_item_id == item_id,
        ContentItemHumanLabel.is_current.is_(True))))


# ---- reads -------------------------------------------------------------------------------------


def test_overview_stats_and_area_cards(db):
    _, profile, items, owner = analysed(db)
    body = client(db, owner).get("/creators/me/content-insights").json()
    assert body["creator_id"] == str(profile.id)
    assert body["status"] == "ready" and body["stale_reasons"] == []
    assert {m["output_type"] for m in body["models"]} == {OUTPUT01, COMMERCIAL, LANGUAGE}
    assert (body["posts_read"], body["posts_total"], body["posts_gated"]) == (4, 6, 1)
    assert body["areas_count"] == 1 and body["fixes"] == 0
    assert body["paid_share"] == pytest.approx(0.2, abs=0.01)  # 1 sponsored of 5 with a result
    assert body["paid_shares"] == {"brand_sponsored": pytest.approx(0.2, abs=0.01)}
    [area] = body["areas"]
    assert area["category"] == FOOD and area["posts"] == 3
    assert area["top_subcategories"] == ["food_and_cooking__recipes"]
    food_ids = {str(i.id) for i in items[:3]}
    assert 1 <= len(area["example_item_ids"]) <= 3
    assert set(area["example_item_ids"]) <= food_ids


def test_posts_rows_filters_and_hidden_counts(db):
    _, _, items, owner = analysed(db)
    api = client(db, owner)
    page = posts(api)
    assert page["counts"] == {"all": 5, "cant_tell": 1, "paid": 1, "fixed": 0}
    assert page["total"] == 5 and page["hidden_failed"] == 1 and page["hidden_pending"] == 0
    rows = {r["item_id"]: r for r in page["items"]}
    assert str(items[5].id) not in rows  # the failed post is hidden (and counted)
    food = rows[str(items[0].id)]
    assert food["topic"] == {"category": FOOD, "subcategory": "food_and_cooking__recipes",
                             "score": pytest.approx(0.91), "source": "MODEL"}
    assert food["language"] == "english" and food["paid"] == {"value": "organic",
                                                               "rule_decided": False}
    assert food["caption_excerpt"] == "Paneer tikka at home" and food["fixed"] is False
    assert food["intent"] == "teach" and food["formats"] == ["tutorial_and_how_to"]
    gated = rows[str(items[4].id)]
    assert gated["intent"] is None and gated["formats"] == []  # nothing is shown for a gated post
    assert gated["topic"]["source"] == "GATED" and gated["topic"]["category"] is None
    assert [r["item_id"] for r in posts(api, "cant_tell")["items"]] == [str(items[4].id)]
    assert [r["item_id"] for r in posts(api, "paid")["items"]] == [str(items[3].id)]
    assert posts(api, "paid")["items"][0]["paid"]["value"] == "brand_sponsored"
    assert posts(api, "fixed")["items"] == []
    # Paging.
    assert len(posts(api, limit=2)["items"]) == 2 and posts(api, offset=4)["total"] == 5


def test_caption_excerpt_is_at_most_120_characters(db):
    long = "Paneer " + "x" * 300
    _, _, items, owner = analysed(db, captions=(long,))
    [row] = posts(client(db, owner))["items"]
    assert len(row["caption_excerpt"]) == 120 and row["caption_excerpt"].endswith("…")


# ---- the fix -------------------------------------------------------------------------------------


def test_a_fix_writes_one_current_creator_label_and_wins_over_the_model(db):
    _, profile, items, owner = analysed(db)
    api = client(db, owner)
    post = items[0]
    response = api.post(f"/creators/me/content-items/{post.id}/topic",
                        json={"category": HEALTH, "subcategory": "health_and_wellness__yoga_and_meditation"})
    assert response.status_code == 200, response.text
    row = response.json()
    assert row["topic"] == {"category": HEALTH, "subcategory": "health_and_wellness__yoga_and_meditation",
                            "score": None, "source": "CREATOR"}
    assert row["fixed"] is True
    labels = current_labels(db, post.id)
    assert {(lbl.field, lbl.value) for lbl in labels} == {
        ("CATEGORY", HEALTH), ("SUBCATEGORY", "health_and_wellness__yoga_and_meditation")}
    assert all(lbl.source == "CREATOR" and lbl.labelled_by == owner.id for lbl in labels)
    assert all(lbl.input_hash == source_input_hash(post.caption, post.metrics_json) for lbl in labels)
    assert all(lbl.prediction_id is not None for lbl in labels)
    # The table and the stats follow; the summary waits for the next refresh.
    assert posts(api, "fixed")["counts"]["fixed"] == 1
    overview = api.get("/creators/me/content-insights").json()
    assert overview["fixes"] == 1
    assert overview["status"] == "stale" and overview["stale_reasons"] == ["correction_not_applied"]


def test_a_second_fix_replaces_the_first_and_drops_a_subcategory_that_no_longer_fits(db):
    _, _, items, owner = analysed(db)
    api = client(db, owner)
    post = items[1]
    api.post(f"/creators/me/content-items/{post.id}/topic",
             json={"category": HEALTH, "subcategory": "health_and_wellness__yoga_and_meditation"})
    api.post(f"/creators/me/content-items/{post.id}/topic", json={"category": "travel"})
    current = current_labels(db, post.id)
    assert [(lbl.field, lbl.value) for lbl in current] == [("CATEGORY", "travel")]
    all_rows = list(db.scalars(select(ContentItemHumanLabel).where(
        ContentItemHumanLabel.content_item_id == post.id)))
    assert len(all_rows) == 3  # two retired (first CATEGORY and SUBCATEGORY), one current
    [row] = [r for r in posts(api, "fixed")["items"]]
    assert row["topic"]["category"] == "travel" and row["topic"]["subcategory"] is None


def test_an_edited_caption_does_not_carry_the_old_fix(db):
    models, _, items, owner = analysed(db)
    api = client(db, owner)
    post = items[2]
    api.post(f"/creators/me/content-items/{post.id}/topic", json={"category": HEALTH})
    assert posts(api, "fixed")["counts"]["fixed"] == 1
    post.caption = "Paneer bhurji, edited caption"
    db.commit()
    run_worker(db, models)  # the worker reads the new caption revision
    page = posts(api)
    assert page["counts"]["fixed"] == 0
    row = next(r for r in page["items"] if r["item_id"] == str(post.id))
    assert row["topic"]["source"] == "MODEL" and row["topic"]["category"] == FOOD


def test_fix_refusals(db):
    models, _, items, owner = analysed(db)
    api = client(db, owner)
    url = f"/creators/me/content-items/{items[0].id}/topic"
    assert api.post(url, json={"category": "not_a_category"}).status_code == 422
    assert api.post(url, json={"category": "unclear"}).status_code == 422
    # A subcategory of another category.
    assert api.post(url, json={"category": FOOD,
                               "subcategory": "health_and_wellness__yoga_and_meditation"}).status_code == 422
    assert api.post(url, json={"category": FOOD, "extra": 1}).status_code == 422
    assert current_labels(db, items[0].id) == []
    # Another creator's post is a plain 404.
    _, other_items = creator(db, ["Paneer roll"])
    run_worker(db, models)
    assert api.post(f"/creators/me/content-items/{other_items[0].id}/topic",
                    json={"category": FOOD}).status_code == 404
    assert current_labels(db, other_items[0].id) == []


def test_flag_off_and_roles(db):
    _, _, items, owner = analysed(db)
    off = client(db, owner, enabled=False)
    assert off.get("/creators/me/content-insights").status_code == 404
    assert off.get("/creators/me/content-insights/posts").status_code == 404
    assert off.post(f"/creators/me/content-items/{items[0].id}/topic",
                    json={"category": FOOD}).status_code == 404
    brand = user(db, UserRole.BRAND)
    db.commit()
    assert client(db, brand).get("/creators/me/content-insights").status_code == 403
    assert client(db).get("/creators/me/content-insights").status_code == 401
    # A creator without a profile yet.
    fresh = user(db, UserRole.CREATOR)
    db.commit()
    assert client(db, fresh).get("/creators/me/content-insights").status_code == 404
