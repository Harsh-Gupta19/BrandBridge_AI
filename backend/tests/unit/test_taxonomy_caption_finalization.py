"""Fixture-only checks for the Instagram caption finalization run (no database access)."""

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/taxonomy_database"))
import caption_finalization as cf  # noqa: E402

TERMS = [
    {"kind": "category", "id": "food_and_cooking", "parent_id": None},
    {"kind": "category", "id": "health_and_wellness", "parent_id": None},
    {"kind": "category", "id": "unclear", "parent_id": None},
    {"kind": "subcategory", "id": "food_and_cooking__recipes", "parent_id": "food_and_cooking"},
    {
        "kind": "subcategory",
        "id": "health_and_wellness__yoga_and_meditation",
        "parent_id": "health_and_wellness",
    },
    {"kind": "subject_tag", "id": "paneer", "parent_id": "food_and_cooking"},
    {"kind": "subject_tag", "id": "asana", "parent_id": "health_and_wellness"},
    {"kind": "subject_tag", "id": "festivals", "parent_id": None},
    {"kind": "editorial_format", "id": "review", "parent_id": None},
    {"kind": "editorial_format", "id": "tutorial_and_how_to", "parent_id": None},
    {"kind": "editorial_format", "id": "tips_and_hacks", "parent_id": None},
    {"kind": "commercial_intent", "id": "organic", "parent_id": None},
    {"kind": "language", "id": "english", "parent_id": None},
]
VOCAB = cf.vocabulary_from_terms(TERMS)
INPUT = {
    "post_id": "p1",
    "sha": "h1",
    "ref_cat": "food_and_cooking",
    "caption": "Paneer tikka at home for Diwali",
}


def good_row(**changes):
    row = {
        "post_id": "p1",
        "sha": "h1",
        "cat_check": "consistent",
        "cap_cat": "food_and_cooking",
        "sub": "food_and_cooking__recipes",
        "sec_cat": None,
        "sec_sub": None,
        "tags": ["paneer", "festivals"],
        "topics": ["paneer tikka"],
        "formats": ["tutorial_and_how_to"],
        "purpose": "teach",
        "commercial": "organic",
        "comm_status": "assigned",
        "lang": "english",
        "lang_detail": "English",
        "style": "instructional",
        "audience": "home cooks",
        "conf": "high",
        "uncertain": False,
        "flags": [],
        "evidence": "Paneer tikka at home",
        "note": "",
    }
    row.update(changes)
    return row


def test_valid_row_passes():
    assert cf.validate_row(good_row(), INPUT, VOCAB) == []


def test_tag_scope_subcategory_parent_and_format_limit_are_enforced():
    errors = cf.validate_row(
        good_row(
            tags=["asana"],
            sub="health_and_wellness__yoga_and_meditation",
            formats=["review", "tips_and_hacks", "tutorial_and_how_to"],
        ),
        INPUT,
        VOCAB,
    )
    joined = " ".join(errors)
    assert "out of scope" in joined and "not under" in joined and "formats" in joined


def test_conflict_follows_cross_category_rule_and_needs_note():
    row = good_row(cat_check="conflict", cap_cat="health_and_wellness", sub=None)
    errors = cf.validate_row(row, INPUT, VOCAB)
    assert any("sec_cat" in e for e in errors) and any("note" in e for e in errors)
    fixed = good_row(
        cat_check="conflict",
        cap_cat="health_and_wellness",
        sub=None,
        sec_cat="health_and_wellness",
        flags=["category_conflict"],
        note="Yoga, not food.",
        tags=["festivals"],
    )
    assert cf.validate_row(fixed, INPUT, VOCAB) == []


def test_unresolved_commercial_and_unseen_evidence_are_rejected_without_reason():
    row = good_row(commercial=None, comm_status="unresolved", evidence="not in caption")
    errors = cf.validate_row(row, INPUT, VOCAB)
    assert any("evidence" in e for e in errors) and any("note" in e for e in errors)


def test_review_purpose_requires_review_format_and_promote_leaves_intent_empty():
    errors = cf.validate_row(good_row(purpose="review"), INPUT, VOCAB)
    assert any("review format" in e for e in errors)
    assert cf.PURPOSES["review"] == "inform" and cf.PURPOSES["promote"] is None


def test_synthetic_selection_is_reproducible_and_spread():
    rows = [
        {"post_id": f"p{c}_{i}", "creator_id": f"c{c}", "ref_cat": ["a", "b"][c % 2]}
        for c in range(20)
        for i in range(10)
    ]
    first = cf.select_synthetic(rows, 41)
    assert [r["post_id"] for r in first] == [r["post_id"] for r in cf.select_synthetic(rows, 41)]
    assert len({r["post_id"] for r in first}) == 41
    per_creator = Counter(r["creator_id"] for r in first)
    assert len(per_creator) == 20 and max(per_creator.values()) <= 3
    per_cat = Counter(r["ref_cat"] for r in first)
    assert abs(per_cat["a"] - per_cat["b"]) <= 1


def test_review_reasons_flag_unusual_rows_only():
    sel = {"organic_or_sponsored": "SPONSORED"}
    assert cf.review_reasons(good_row(), {"organic_or_sponsored": "ORGANIC"}) == []
    assert "conflicts_source_sponsored_field" in cf.review_reasons(good_row(), sel)


def test_hashtags_are_deterministic_and_skip_urls():
    text = "Try it #Paneer #दिवाली #a_b https://x.com/#frag #"
    assert cf.extract_hashtags(text) == ["#Paneer", "#दिवाली", "#a_b"]


def test_final_revision_preserves_original_and_rejects_tampering(tmp_path):
    import json

    b = tmp_path / "b001"
    b.mkdir()
    (b / "final.jsonl").write_text("original\n")
    (b / "final_summary.json").write_text("{}")
    assert cf.final_paths(b) == (b / "final.jsonl", b / "final_summary.json")
    revision = b / "final_revisions" / "g3"
    revision.mkdir(parents=True)
    (revision / "final.jsonl").write_text("corrected\n")
    (revision / "final_summary.json").write_text("{}")
    pointer = {
        "original_final_sha256": cf.sha256_file(b / "final.jsonl"),
        "final": {
            "path": "final_revisions/g3/final.jsonl",
            "sha256": cf.sha256_file(revision / "final.jsonl"),
        },
        "summary": {
            "path": "final_revisions/g3/final_summary.json",
            "sha256": cf.sha256_file(revision / "final_summary.json"),
        },
    }
    (b / "active_final_revision.json").write_text(json.dumps(pointer))
    assert cf.final_paths(b) == (revision / "final.jsonl", revision / "final_summary.json")
    (revision / "final.jsonl").write_text("changed\n")
    import pytest

    with pytest.raises(RuntimeError, match="hash differs"):
        cf.final_paths(b)
    assert (b / "final.jsonl").read_text() == "original\n"


def test_authorship_requires_roster_and_preserves_mixed_authors(tmp_path, monkeypatch):
    import json

    import pytest

    monkeypatch.setattr(cf, "RUN_DIR", tmp_path)
    cf.batch_authorship.cache_clear()
    with pytest.raises(RuntimeError, match="Missing per-post"):
        cf.authorship_record("b001", "p1")
    b = tmp_path / "b001"
    b = tmp_path / "batches" / "b001"
    b.mkdir(parents=True)
    (b / "authorship.json").write_text(
        json.dumps(
            {"records": {"p1": {"primary": "legacy Claude"}, "p2": {"primary": "Codex assistant"}}}
        )
    )
    assert cf.authorship_record("b001", "p1")["primary"] == "legacy Claude"
    assert cf.authorship_record("b001", "p2")["primary"] == "Codex assistant"
    cf.batch_authorship.cache_clear()
