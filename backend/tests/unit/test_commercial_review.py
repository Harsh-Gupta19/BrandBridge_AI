import pytest

from app.ml.training.commercial_review import (
    COMMERCIAL_LABELS,
    commercial_review_marker,
    prepare_commercial_training_rows,
)


@pytest.mark.parametrize("label", sorted(COMMERCIAL_LABELS))
def test_assigned_labels_do_not_claim_new_review(label):
    value = commercial_review_marker(label, {})
    assert value["state"] == "assigned" and value["training_loss_mask"]
    assert not value["new_semantic_review_performed"]


def test_unresolved_and_pending_are_distinct_and_masked():
    assert (
        commercial_review_marker(None, {"commercial_intent": {"status": "unresolved"}})["state"]
        == "reviewed_unresolved"
    )
    assert (
        commercial_review_marker(None, {"commercial_intent": {"source": "WEAK_RULE"}})["state"]
        == "pending_review"
    )
    assert not commercial_review_marker(None, None)["training_loss_mask"]


def test_explicit_unresolved_marker_survives():
    value = commercial_review_marker(
        None, {"field_review": {"commercial_intent": {"state": "reviewed_unresolved"}}}
    )
    assert value["state"] == "reviewed_unresolved" and not value["training_loss_mask"]


def test_pending_additional_review_reason_is_retained():
    value = commercial_review_marker(
        None,
        {
            "field_review": {
                "commercial_intent": {
                    "state": "pending_review",
                    "reason_code": "requires_semantic_review",
                }
            }
        },
    )
    assert value["reason_code"] == "requires_semantic_review"
    assert not value["training_loss_mask"]


def test_masks_and_weights_use_selected_assigned_population():
    records = [
        {
            "post_id": str(i),
            "split": "train",
            "prose_group_id": "same",
            "commercial_intent_id": label,
        }
        for i, label in enumerate(["organic", None, "brand_sponsored"])
    ]
    records.append(
        {
            "post_id": "v",
            "split": "validation",
            "prose_group_id": "same",
            "commercial_intent_id": "organic",
        }
    )
    result = prepare_commercial_training_rows(records)
    assert [r["commercial_sample_weight"] for r in result] == [0.5, 0.0, 0.5, 1.0]
    assert records[1]["commercial_intent_id"] is None


def test_hashtag_only_records_keep_individual_weights():
    records = [
        {
            "post_id": str(i),
            "split": "train",
            "prose_group_id": None,
            "commercial_intent_id": "brand_sponsored",
        }
        for i in [1, 2]
    ]
    assert [r["commercial_sample_weight"] for r in prepare_commercial_training_rows(records)] == [
        1.0,
        1.0,
    ]


def test_bad_labels_duplicate_posts_and_unassigned_splits_rejected():
    with pytest.raises(ValueError):
        commercial_review_marker("unresolved", {})
    record = {"post_id": "1", "split": "train", "commercial_intent_id": "organic"}
    with pytest.raises(ValueError):
        prepare_commercial_training_rows([record, record])
    with pytest.raises(ValueError):
        prepare_commercial_training_rows([{**record, "split": None}])
