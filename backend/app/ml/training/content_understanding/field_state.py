"""Per-field training state for the seven dimensions (field_state_v1).

Each dimension of an annotation row gets one state:

- ``labeled``: the value is used for training and scoring. Tags and formats are
  positives-only: a labeled post says which tags/formats apply, never which do not.
- ``reviewed_empty``: a reviewer looked and found no applicable tag/format. Kept for the
  record, but never used as a negative.
- ``not_annotated``: masked for this dimension (``mask_reason`` says why).

Category ``unclear`` is ``labeled``: it is the rule-gate label, excluded from 14-class head
training and scoring and used only to evaluate the gate. A row that matches no rule raises
``FieldStateError``; nothing is guessed.
"""

from collections.abc import Mapping
from typing import Any

VERSION = "field_state_v1"

LABELED = "labeled"
REVIEWED_EMPTY = "reviewed_empty"
NOT_ANNOTATED = "not_annotated"

DIMENSIONS = (
    "category",
    "subcategory",
    "subject_tags",
    "editorial_format",
    "intent",
    "commercial_intent",
    "language",
)


class FieldStateError(ValueError):
    """An annotation row does not match any field-state rule."""


def _review(row: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    meta = row.get("field_metadata") or {}
    return (meta.get("field_review") or {}).get(key) or {}


def _state(state: str, mask_reason: str | None = None) -> dict[str, str | None]:
    return {"state": state, "mask_reason": mask_reason}


def _single(row, column, review_key, empty_rules):
    if row.get(column) is not None:
        return _state(LABELED)
    review = _review(row, review_key)
    rule = empty_rules.get(review.get("state"))
    if rule is None:
        raise FieldStateError(f"{column}: empty with review state {review.get('state')!r}")
    return rule(review) if callable(rule) else rule


def _multi(row, column, review_key):
    if row.get(column):
        return _state(LABELED)
    review = _review(row, review_key)
    state = review.get("state")
    if state is None:
        return _state(NOT_ANNOTATED, "never_reviewed")
    if state == "reviewed_empty":
        return _state(REVIEWED_EMPTY, review.get("reason_code") or "reviewed_empty")
    if state == "pending_review":
        return _state(NOT_ANNOTATED, review.get("reason_code") or "pending_review")
    raise FieldStateError(f"{column}: empty with review state {state!r}")


def _intent(row):
    if row.get("intent_id") is not None:
        return _state(LABELED)
    state = _review(row, "intent").get("state")
    if state == "not_applicable":
        return _state(NOT_ANNOTATED, "not_applicable")
    if state in (None, "intentional_blank"):
        # Promote-to-null policy: "promote" is commercial intent, not an intent.
        return _state(NOT_ANNOTATED, "promote_ambiguous")
    raise FieldStateError(f"intent_id: empty with review state {state!r}")


def derive_field_states(row: Mapping[str, Any]) -> dict[str, dict[str, str | None]]:
    """Return {dimension: {"state", "mask_reason"}} for one annotation row."""
    if row.get("category_id") is None:
        raise FieldStateError("category_id is empty")
    if row.get("language_id") is None:
        raise FieldStateError("language_id is empty")
    return {
        "category": _state(LABELED),
        "subcategory": _single(
            row,
            "subcategory_id",
            "subcategory",
            {
                "reviewed_empty": lambda r: _state(
                    NOT_ANNOTATED, "reviewed_empty:" + (r.get("reason_code") or "unspecified")
                ),
                "pending_review": _state(NOT_ANNOTATED, "pending_review"),
            },
        ),
        "subject_tags": _multi(row, "subject_tag_ids", "subject_tags"),
        "editorial_format": _multi(row, "editorial_format_ids", "editorial_formats"),
        "intent": _intent(row),
        "commercial_intent": _single(
            row,
            "commercial_intent_id",
            "commercial_intent",
            {"reviewed_unresolved": _state(NOT_ANNOTATED, "reviewed_unresolved")},
        ),
        "language": _state(LABELED),
    }


def field_state_record(row: Mapping[str, Any], run_id: str) -> dict[str, Any]:
    """The value stored at field_metadata.field_state."""
    return {
        "version": VERSION,
        "run_id": run_id,
        "label_status": row.get("status"),
        "dimensions": derive_field_states(row),
    }
