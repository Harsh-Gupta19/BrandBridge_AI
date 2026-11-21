"""Taxonomy single source, id mapping, vector hand-off and typed snapshot evidence."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core import taxonomy
from app.models.output01_storage import hash_bytes, hash_hex
from app.services import content_vectors
from app.services.content_aggregate import summarize, typed_evidence
from app.services.taxonomy import TaxonomyNotSeededError, TaxonomyService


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


def test_seed_rows_match_file_and_keep_hierarchy():
    rows = taxonomy.seed_rows()
    assert len(rows) == 211
    by_id = {(r["kind"], r["term_id"]): r for r in rows}
    sub = by_id[("subcategory", "food_and_cooking__recipes")]
    assert (sub["parent_kind"], sub["parent_id"]) == ("category", "food_and_cooking")
    assert by_id[("subject_tag", "festivals")]["parent_id"] is None  # cross-cutting
    assert by_id[("category", "unclear")]["selectable"] is False


def test_input_hash_round_trip_is_32_bytes():
    h = "ab" * 32
    assert len(hash_bytes(h)) == 32 and hash_hex(hash_bytes(h)) == h
    assert hash_bytes(None) is None
    with pytest.raises(ValueError):
        hash_bytes("ab" * 16)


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


def test_typed_evidence_from_summary():
    def record(category, language, iso, commercial, band="low"):
        return {
            "01": {"status": "completed", "category": category, "subcategory": None,
                   "subject_tags": [], "editorial_format": [], "intent": "teach"},
            "02": {"status": "completed", "commercial_intent": commercial, "confidence_band": band},
            "03": {"status": "completed", "language_group": language, "script": "Latin",
                   "iso_languages": iso},
        }

    records = [record("food_and_cooking", "english", ["en"], "organic")] * 8 + [
        record("travel", "hinglish", ["hi", "en"], "brand_sponsored", "high"),
        record("unclear", "unclear", ["und"], "organic"),
    ]
    evidence = typed_evidence(summarize(records))
    assert evidence["posts_analysed"] == 10
    assert evidence["evidence_category_ids"] == ["food_and_cooking"]  # travel is only 10%
    assert evidence["evidence_iso_codes"] == ["en"]  # und never counts
    assert evidence["sponsored_share"] == 0.1
    assert evidence["sufficient_support"] is True


class _Repo:
    def __init__(self, rows):
        self.rows = rows

    def terms(self, version):
        return self.rows if version == taxonomy.version() else []


def test_taxonomy_service_reads_seeded_version_and_refuses_empty():
    service = TaxonomyService.__new__(TaxonomyService)
    service.repo = _Repo([])
    with pytest.raises(TaxonomyNotSeededError):
        service.current()
    row = SimpleNamespace(
        kind="language", term_id="hinglish", parent_id=None, name="Hinglish",
        definition="Romanised Hindi …", iso_codes=["hi", "en"], selectable=True, sort_order=1,
    )
    service.repo = _Repo([row])
    out = service.current()
    assert out.taxonomy_version == "1.1-draft"
    assert json.loads(out.model_dump_json())["terms"][0]["iso_codes"] == ["hi", "en"]
