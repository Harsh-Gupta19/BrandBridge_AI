"""Taxonomy file, id mapping, GET /taxonomy, caption revision hash and the vector hand-off.

Adapted from Mohit's tests/unit/test_content_taxonomy_storage.py (feature/mohit-work-2026-11-12):
the taxonomy is served from the JSON file (no taxonomy_terms table), so the seeded-table tests
became file/route tests; storage-format tests live with the 0015 storage tests.
"""

import hashlib
import json
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1.endpoints import taxonomy as endpoints
from app.core import taxonomy
from app.core.output01_inputs import source_input_hash
from app.models.user import User
from app.services import content_vectors
from app.services.taxonomy import TaxonomyService


def test_taxonomy_file_is_complete_and_ids_are_snake_case():
    data = taxonomy.load()
    counts = {}
    for term in data["terms"]:
        counts[term["kind"]] = counts.get(term["kind"], 0) + 1
        assert term["id"] == term["id"].lower() and " " not in term["id"]
    assert counts == {
        "category": 15,
        "subcategory": 74,
        "subject_tag": 90,
        "editorial_format": 16,
        "intent": 7,
        "commercial_intent": 4,
        "language": 5,
    }
    assert taxonomy.version() == "1.1-draft"


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        ("commercial_intent", "Brand-sponsored", "brand_sponsored"),
        ("commercial_intent", "Affiliate-marketplace", "affiliate_marketplace"),
        ("commercial_intent", "Affiliate / marketplace", "affiliate_marketplace"),
        ("commercial_intent", "organic", "organic"),
        ("language", "Other Indian languages & dialects", "other_indian_languages_and_dialects"),
        ("language", "Hinglish", "hinglish"),
    ],
)
def test_display_names_map_to_ids(kind, value, expected):
    assert taxonomy.to_id(kind, value) == expected


def test_unknown_values_are_refused():
    with pytest.raises(ValueError):
        taxonomy.to_id("commercial_intent", "Sponsored")
    with pytest.raises(ValueError):
        taxonomy.ids("hashtag")


def test_language_groups_carry_iso_codes_for_eligibility():
    assert taxonomy.iso_codes("hinglish") == ["hi", "en"]
    assert taxonomy.iso_codes("english") == ["en"]
    assert taxonomy.iso_codes("unclear") == []
    assert "mr" in taxonomy.iso_codes("other_indian_languages_and_dialects")


def test_term_rows_match_file_and_keep_hierarchy():
    rows = taxonomy.term_rows()
    assert len(rows) == 211
    by_id = {(r["kind"], r["term_id"]): r for r in rows}
    assert by_id[("subcategory", "food_and_cooking__recipes")]["parent_id"] == "food_and_cooking"
    assert by_id[("subject_tag", "festivals")]["parent_id"] is None  # cross-cutting
    assert by_id[("category", "unclear")]["selectable"] is False
    assert [r["sort_order"] for r in rows if r["kind"] == "language"] == [0, 1, 2, 3, 4]


def test_service_serves_the_file_version():
    out = TaxonomyService().current()
    assert out.taxonomy_version == "1.1-draft" and len(out.terms) == 211
    hinglish = next(t for t in out.terms if t.term_id == "hinglish")
    assert hinglish.kind == "language" and hinglish.iso_codes == ["hi", "en"]


def test_taxonomy_route_requires_sign_in_and_needs_no_database():
    api = FastAPI()
    api.include_router(endpoints.router)
    with TestClient(api) as client:
        assert client.get("/taxonomy").status_code == 401
        api.dependency_overrides[get_current_user] = lambda: User(id=uuid4())
        response = client.get("/taxonomy")
    assert response.status_code == 200
    body = response.json()
    assert body["taxonomy_version"] == "1.1-draft"
    assert set(body["terms"][0]) == {
        "kind", "term_id", "parent_id", "name", "definition", "iso_codes", "selectable",
        "sort_order",
    }


def test_source_input_revision_v1_is_exact_and_ignores_other_metadata():
    expected = hashlib.sha256(json.dumps(
        {"version": "source_input_revision_v1", "caption": "A lovely day",
         "stored_hashtags": ["#viral"], "preprocessing": "output01_preprocess_v1"},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()
    assert source_input_hash("A lovely day", {"hashtags": ["#viral"]}) == expected
    assert source_input_hash("A lovely day", {}) == source_input_hash(
        "A lovely day", {"other_metadata": 123}
    )
    assert source_input_hash("Caption", {"hashtags": "bad"}) != source_input_hash(
        "Caption", {"hashtags": "different_bad"}
    )
    assert source_input_hash("Edited", None) != source_input_hash("Edited!", None)
    assert len(source_input_hash("x", None)) == 64


def test_vector_hand_off_is_taken_once_and_bounded():
    content_vectors.clear()
    item = uuid4()
    content_vectors.remember(item, "h", [0.5, 0.5])
    assert content_vectors.take(item, "h") == [0.5, 0.5]
    assert content_vectors.take(item, "h") is None
    for i in range(content_vectors._LIMIT + 10):
        content_vectors.remember(i, "h", [0.0])
    assert content_vectors.take(0, "h") is None  # oldest evicted
    content_vectors.clear()
