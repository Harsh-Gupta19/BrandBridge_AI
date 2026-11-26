"""Commercial annotation lifecycle and training masks, separate from four label IDs."""

from typing import Any

COMMERCIAL_LABELS = frozenset(
    {"organic", "brand_sponsored", "affiliate_marketplace", "self_promotion"}
)
REVIEW_VERSION = "commercial_review_v1"


def commercial_review_marker(label: str | None, metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Derive state without claiming a new semantic or human review."""
    meta = metadata or {}
    if label is not None and label not in COMMERCIAL_LABELS:
        raise ValueError(f"Unknown commercial taxonomy label: {label}")
    prior = (meta.get("field_review") or {}).get("commercial_intent") or {}
    source = meta.get("commercial_intent") or {}
    if label is not None:
        state, reason = "assigned", "existing_assigned_label"
    elif source.get("status") == "unresolved" or prior.get("state") == "reviewed_unresolved":
        state, reason = "reviewed_unresolved", "commercial_type_not_established"
    else:
        state = "pending_review"
        reason = (
            prior.get("reason_code")
            if prior.get("reason_code")
            in ["requires_semantic_review", "category_adjudication_required"]
            else "no_explicit_review_decision_recorded"
        )
    return {
        "schema_version": REVIEW_VERSION,
        "state": state,
        "reason_code": reason,
        "training_loss_mask": state == "assigned",
        "derivation": "existing_label_and_review_metadata",
        "new_semantic_review_performed": False,
    }


def prepare_commercial_training_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add masks/weights; caller must apply these to loss. Does not retrain models.

    Weight denominators use only assigned rows in the selected population/split.
    Hashtag-only records have individual IDs because a disclosure may be hashtag-only.
    """
    counts: dict[tuple[str, str], int] = {}
    output = []
    seen: set[str] = set()
    for row in records:
        post_id = str(row["post_id"])
        if post_id in seen:
            raise ValueError(f"Duplicate post_id: {post_id}")
        seen.add(post_id)
        split = row.get("split")
        if split not in {"train", "validation", "test"}:
            raise ValueError("Choose an explicit train/validation/test split assignment")
        marker = commercial_review_marker(
            row.get("commercial_intent_id"), row.get("field_metadata")
        )
        key = (
            split,
            "prose:" + row["prose_group_id"] if row.get("prose_group_id") else "post:" + post_id,
        )
        if marker["training_loss_mask"]:
            counts[key] = counts.get(key, 0) + 1
        output.append(
            {
                **row,
                "commercial_review_state": marker["state"],
                "commercial_loss_mask": marker["training_loss_mask"],
            }
        )
    for row in output:
        key = (
            row["split"],
            "prose:" + row["prose_group_id"]
            if row.get("prose_group_id")
            else "post:" + str(row["post_id"]),
        )
        row["commercial_sample_weight"] = 1.0 / counts[key] if row["commercial_loss_mask"] else 0.0
    return output
