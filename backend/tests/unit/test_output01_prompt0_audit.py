"""Fixture-only Prompt 0 contracts; no database, captions, model or network."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "output01_audit", ROOT / "experiments/output_01/audit.py"
)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def row(**updates):
    return {
        "field_metadata": {},
        "mapping_metadata": {},
        "category_id": "food_and_cooking",
        "subcategory_id": None,
        "subject_tag_ids": [],
        "editorial_format_ids": [],
        "intent_id": None,
        "prior_topics": None,
        "run_id": "import",
        **updates,
    }


def test_unknown_empty_is_not_a_negative():
    flags = audit.eligibility(row(), "ai")
    assert flags["category_known"]
    assert not flags["subject_tags_known"]
    assert not flags["editorial_format_known"]
    assert not flags["all_five_known"]


def test_owner_confirmed_finalized_establishes_empty_multilabel_completeness():
    flags = audit.eligibility(row(mapping_metadata={"finalized": "yes"}), "ai")
    assert flags["effective_finalized"] and flags["editorial_format_known"]
    assert flags["subject_tags_known"]
    assert flags["subcategory_assessed"] and not flags["subcategory_known"]
    assert flags["intent_assessed"] and not flags["intent_known"]


def test_ai_finalized_retains_original_workbook_flag_and_empty_assessment():
    flags = audit.eligibility(
        row(
            run_id="ai",
            field_metadata={
                "completion": {"state": "ai_finalized"},
                "subject_tags": {"source": "AI_DIRECT_SEMANTIC"},
            },
        ),
        "ai",
    )
    assert flags["effective_finalized"] and not flags["workbook_finalized"]
    assert flags["subject_tags_known"] and flags["editorial_format_known"]
    assert not flags["intent_known"]


def test_nonempty_topics_vs_placeholder_and_positive_format():
    assert audit.eligibility(row(prior_topics=["paneer"]), "ai")["subject_tags_known"]
    assert not audit.eligibility(row(prior_topics="[]"), "ai")["subject_tags_known"]
    assert audit.eligibility(row(editorial_format_ids=["review"]), "ai")["editorial_format_known"]


def test_unbound_ai_run_is_rejected():
    with pytest.raises(ValueError, match="Unrecognized"):
        audit.eligibility(
            row(run_id="unknown", field_metadata={"completion": {"state": "ai_finalized"}}), "ai"
        )


def test_category_unclear_is_not_trainable_and_no_parent_skips_subcategory():
    assert not audit.eligibility(row(category_id="unclear"), "ai")["category_trainable_before_gate"]
    assert not audit.eligibility(row(category_id=None, subcategory_id="orphan"), "ai")[
        "subcategory_known"
    ]


def test_exact_label_binding_reports_mismatch_without_renaming():
    appendix = "\n".join(
        f"### 3.{n} x\n```\n0 {value}\n```"
        for n, value in [
            (1, "Food"),
            (2, "Food > Recipe"),
            (3, "tag display Food"),
            (4, "Review"),
            (5, "Teach"),
        ]
    )
    terms = [
        {"kind": "category", "id": "food", "name": "Food"},
        {"kind": "subcategory", "id": "recipe", "name": "Recipe", "parent_id": "food"},
        {"kind": "subject_tag", "id": "tag", "name": "display"},
        {"kind": "editorial_format", "id": "review", "name": "Review"},
        {"kind": "intent", "id": "teach", "name": "Teach"},
    ]
    mapped, errors = audit.appendices_map(terms, appendix)
    assert not errors and mapped["subcategory"][0]["id"] == "recipe"
    _, errors = audit.appendices_map(terms, appendix.replace("0 Review", "0 Changed"))
    assert errors == ["editorial_format index 0: Changed"]
