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
