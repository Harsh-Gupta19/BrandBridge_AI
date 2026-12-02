"""Search keyword fallback (Matching v3.1, MATCHING_V2_ENABLED): an entity without a current
vector is matched by keyword only, with the reason, instead of making the whole search fail."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.schemas.search import SearchRequest
from app.services.search import SearchIndexUnavailable, SearchService
from tests.unit import test_global_search as gs

db = gs.db


def _stale_brand(db) -> BrandProfile:
    """A product change: the brand's search text changes and its stored vector is out of date."""
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Gadget House"))
    db.add(BrandProduct(brand_id=brand.id, name="Protein supplement",
                        description="Nutrition mix", category="food"))
    db.commit()
    return brand


def test_without_the_flag_one_missing_vector_still_fails_the_search(db):
    _stale_brand(db)
    with pytest.raises(SearchIndexUnavailable):
        SearchService(db, gs.FakeEncoder()).search(SearchRequest(q="protein"))


def test_with_the_flag_that_entity_is_matched_by_keyword_only(db):
    brand = _stale_brand(db)
    service = SearchService(db, gs.FakeEncoder(), keyword_fallback=True)
    response = service.search(SearchRequest(q="protein"))
    assert response.keyword_only == 1
    hit = next(h for h in response.items if h.id == brand.id)
    assert hit.reason == "Keyword relevance (no current vector for this entry)"
    assert hit.semantic_similarity == -1.0 and hit.lexical_score > 0
    others = [h for h in response.items if h.id != brand.id]
    assert others and all(h.semantic_similarity == 1 for h in others)  # still semantic
    # an entity without a vector and without the words is not returned
    assert all(h.id != brand.id for h in service.search(SearchRequest(q="yoga")).items)


def test_the_field_is_absent_when_the_flag_is_off(db):
    response = SearchService(db, gs.FakeEncoder()).search(SearchRequest(q="protein"))
    assert "keyword_only" not in response.model_dump()


# ---- Self-heal (SEARCH_KEYWORD_FALLBACK): global search never 503s for one missing vector, and
# the route encodes the missing entries in the background ------------------------------------


def _api(db, monkeypatch, encoder):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.deps import get_current_user
    from app.core.config import settings
    from app.database.session import get_db
    from app.models.user import User
    from app.services import search_refresh

    monkeypatch.setattr(settings, "search_keyword_fallback", True)
    monkeypatch.setattr(settings, "search_refresh_on_save", True)
    monkeypatch.setattr(gs.endpoints, "get_search_encoder", lambda: encoder)
    monkeypatch.setattr(search_refresh, "_encoder", lambda: encoder)
    api = FastAPI()
    api.include_router(gs.endpoints.router)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[get_current_user] = lambda: User(id=gs.uuid4())
    return TestClient(api)


def test_route_answers_with_a_missing_vector_and_heals_it(db, monkeypatch):
    encoder = gs.FakeEncoder()
    brand = _stale_brand(db)
    with _api(db, monkeypatch, encoder) as client:
        first = client.get("/search?q=protein")
        assert first.status_code == 200
        assert first.json()["keyword_only"] == 1
        assert any(h["id"] == str(brand.id) for h in first.json()["items"])
        # The background task ran after the response: the vector is current now.
        db.expire_all()
        second = client.get("/search?q=protein")
        assert second.status_code == 200 and second.json()["keyword_only"] == 0
    assert encoder.encoded == 1  # only the stale brand was encoded
    SearchService(db, gs.FakeEncoder()).search(SearchRequest(q="protein"))  # strict read passes


def test_route_without_the_model_still_answers_by_keyword(db, monkeypatch):
    from app.ai.embeddings.search_encoder import EncoderUnavailable
    from app.services import search_refresh

    _stale_brand(db)
    with _api(db, monkeypatch, gs.FakeEncoder()) as client:
        def no_model():
            raise EncoderUnavailable("no model")

        monkeypatch.setattr(search_refresh, "_encoder", no_model)
        response = client.get("/search?q=protein")
        assert response.status_code == 200 and response.json()["keyword_only"] == 1


def test_refresh_missing_skips_entities_already_in_flight(db, monkeypatch):
    from app.core.config import settings
    from app.schemas.search import SearchKind
    from app.services import search_refresh

    brand = _stale_brand(db)
    monkeypatch.setattr(settings, "search_refresh_on_save", True)
    calls = []
    monkeypatch.setattr(search_refresh, "_index", lambda _db, ids: calls.append(ids))
    key = (SearchKind.BRAND, brand.id)
    search_refresh._in_flight.add(key)
    try:
        search_refresh.refresh_missing(db.get_bind(), {key})
        assert calls == []
    finally:
        search_refresh._in_flight.discard(key)
    search_refresh.refresh_missing(db.get_bind(), {key})
    assert calls == [{key}] and key not in search_refresh._in_flight
