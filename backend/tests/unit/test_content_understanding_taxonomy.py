"""Experiment taxonomy: pinned file, structure identical to production, 14 trained categories."""

import json
from pathlib import Path

import pytest

from app.ml.training.content_understanding import taxonomy as tx

PRODUCTION = (
    Path(tx.__file__).resolve().parents[3] / "core" / "taxonomy" / "brandbridge_taxonomy.json"
)


def test_file_matches_pin():
    assert tx.taxonomy_sha256() == tx.TAXONOMY_SHA256
    assert tx.load_taxonomy()["taxonomy_version"] == "1.1-draft"


def test_term_counts_and_definitions():
    terms = tx.load_taxonomy()["terms"]
    counts = {k: len(tx.term_ids(k)) for k in {t["kind"] for t in terms}}
    assert counts == {
        "category": 15,
        "subcategory": 74,
        "subject_tag": 90,
        "editorial_format": 16,
        "intent": 7,
        "commercial_intent": 4,
        "language": 5,
    }
    assert all(t.get("definition") for t in terms)


def test_ids_kinds_parents_and_order_match_production():
    prod = json.loads(PRODUCTION.read_text(encoding="utf-8"))
    key = lambda t: (t["kind"], t["id"], t.get("parent_id"))  # noqa: E731
    assert [key(t) for t in tx.load_taxonomy()["terms"]] == [key(t) for t in prod["terms"]]


def test_unclear_is_the_gate_not_a_trained_category():
    trained = tx.trained_category_ids()
    assert len(trained) == 14 and tx.GATE_CATEGORY not in trained


def test_changed_file_is_refused(monkeypatch):
    tx.load_taxonomy.cache_clear()
    monkeypatch.setattr(tx, "TAXONOMY_SHA256", "0" * 64)
    with pytest.raises(tx.TaxonomyPinError):
        tx.load_taxonomy()
    tx.load_taxonomy.cache_clear()
