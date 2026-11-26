"""field_state_v1 rules for the seven dimensions."""

import pytest

from app.ml.training.content_understanding import field_state as fs


def row(**overrides):
    base = {
        "category_id": "food_and_cooking",
        "subcategory_id": "food_and_cooking__recipes",
        "subject_tag_ids": ["breakfast"],
        "editorial_format_ids": ["tutorial"],
        "intent_id": "teach",
        "commercial_intent_id": "organic",
        "language_id": "english",
        "status": "model_prediction",
        "field_metadata": {},
    }
    return {**base, **overrides}


def review(**fields):
    return {"field_review": {k: v for k, v in fields.items()}}


def states(r):
    return {k: (v["state"], v["mask_reason"]) for k, v in fs.derive_field_states(r).items()}


def test_fully_labeled_row():
    assert set(states(row()).values()) == {(fs.LABELED, None)}
    assert tuple(fs.derive_field_states(row())) == fs.DIMENSIONS


def test_unclear_category_and_language_are_labeled():
    s = states(
        row(
            category_id="unclear",
            subcategory_id=None,
            language_id="unclear",
            field_metadata=review(subcategory={"state": "reviewed_empty"}),
        )
    )
    assert s["category"] == s["language"] == (fs.LABELED, None)


def test_subcategory_empty_is_masked_with_its_review_reason():
    s = states(
        row(
            subcategory_id=None,
            field_metadata=review(
                subcategory={"state": "reviewed_empty", "reason_code": "insufficient_evidence"}
            ),
        )
    )
    assert s["subcategory"] == (fs.NOT_ANNOTATED, "reviewed_empty:insufficient_evidence")
    pending = row(
        subcategory_id=None, field_metadata=review(subcategory={"state": "pending_review"})
    )
    assert states(pending)["subcategory"] == (fs.NOT_ANNOTATED, "pending_review")


def test_subcategory_empty_without_review_is_refused():
    with pytest.raises(fs.FieldStateError):
        fs.derive_field_states(row(subcategory_id=None))


@pytest.mark.parametrize(
    ("intent_review", "reason"),
    [
        (None, "promote_ambiguous"),
        ({"state": "intentional_blank"}, "promote_ambiguous"),
        ({"state": "not_applicable"}, "not_applicable"),
    ],
)
def test_intent_masks(intent_review, reason):
    meta = review(intent=intent_review) if intent_review else {}
    assert states(row(intent_id=None, field_metadata=meta))["intent"] == (fs.NOT_ANNOTATED, reason)


def test_commercial_unresolved_is_masked():
    r = row(
        commercial_intent_id=None,
        field_metadata=review(commercial_intent={"state": "reviewed_unresolved"}),
    )
    assert states(r)["commercial_intent"] == (fs.NOT_ANNOTATED, "reviewed_unresolved")


def test_tags_and_formats_are_positives_only():
    r = row(
        subject_tag_ids=[],
        editorial_format_ids=[],
        field_metadata=review(
            subject_tags={"state": "reviewed_empty", "reason_code": "insufficient_evidence"},
            editorial_formats={
                "state": "pending_review",
                "reason_code": "category_adjudication_required",
            },
        ),
    )
    s = states(r)
    assert s["subject_tags"] == (fs.REVIEWED_EMPTY, "insufficient_evidence")
    assert s["editorial_format"] == (fs.NOT_ANNOTATED, "category_adjudication_required")
    never = states(row(subject_tag_ids=[]))["subject_tags"]
    assert never == (fs.NOT_ANNOTATED, "never_reviewed")


def test_value_wins_over_a_stale_empty_review():
    r = row(field_metadata=review(subject_tags={"state": "reviewed_empty"}))
    assert states(r)["subject_tags"] == (fs.LABELED, None)


def test_missing_category_or_language_is_refused():
    for column in ("category_id", "language_id"):
        with pytest.raises(fs.FieldStateError):
            fs.derive_field_states(row(**{column: None}))


def test_record_carries_version_run_and_label_status():
    rec = fs.field_state_record(row(status="imported_finalized"), "run-x")
    assert rec["version"] == "field_state_v1" and rec["run_id"] == "run-x"
    assert rec["label_status"] == "imported_finalized"
