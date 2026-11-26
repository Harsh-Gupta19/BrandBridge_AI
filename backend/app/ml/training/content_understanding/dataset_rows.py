"""Build dataset_v1 rows from annotation records (pure functions, no database).

One row per annotated post. Creator ids are pseudonymised; no handles, names, profile
URLs or external ids are carried. Each of the seven dimensions has its label(s), field
state and mask reason (field_state_v1, re-derived and checked against the stored value).
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from app.ml.training.content_understanding.field_state import derive_field_states
from app.ml.training.content_understanding.pseudonym import pseudonymise

DATASET_VERSION = "dataset_v1"
SPLITS = ("train", "validation", "test")

# Earliest plausible publication date per platform (public launch).
PLATFORM_START = {
    "YOUTUBE": datetime(2005, 4, 23, tzinfo=UTC),
    "INSTAGRAM": datetime(2010, 10, 6, tzinfo=UTC),
}

LABEL_COLUMNS = {
    "category": "category_id",
    "subcategory": "subcategory_id",
    "subject_tags": "subject_tag_ids",
    "editorial_format": "editorial_format_ids",
    "intent": "intent_id",
    "commercial_intent": "commercial_intent_id",
    "language": "language_id",
}

FORBIDDEN_COLUMNS = {
    "creator_id",
    "handle",
    "profile_url",
    "external_account_id",
    "external_content_id",
    "profile_id",
    "url",
}


class DatasetBuildError(ValueError):
    """A source record breaks a dataset rule."""


def published_at_status(value: datetime | None, platform: str, exported_at: datetime) -> str:
    if value is None:
        return "missing"
    start = PLATFORM_START.get(platform)
    if value.tzinfo is None or value > exported_at or (start and value < start):
        return "invalid"
    return "valid"


def has_title(caption: str | None, metrics: Mapping[str, Any] | None) -> bool:
    """True only when a stored title exists and the caption starts with it."""
    title = (metrics or {}).get("title")
    return bool(isinstance(title, str) and title.strip() and (caption or "").startswith(title))


def _source(status: str | None) -> str:
    if status not in ("imported_finalized", "model_prediction"):
        raise DatasetBuildError("unknown or missing pre-freeze label status")
    return "imported" if status == "imported_finalized" else "ai"


def build_row(rec: Mapping[str, Any], salt: bytes, exported_at: datetime) -> dict[str, Any]:
    split = rec["ml_split"]
    if split not in SPLITS:
        raise DatasetBuildError("post without a profile split")
    states = derive_field_states(rec)
    stored = ((rec.get("field_metadata") or {}).get("field_state") or {}).get("dimensions")
    if stored != states:
        raise DatasetBuildError("stored field_state differs from the field_state_v1 rules")
    metrics = rec.get("metrics_json") or {}
    row: dict[str, Any] = {
        "post_id": str(rec["post_id"]),
        "creator_pid": pseudonymise(rec["creator_id"], salt),
        "platform": rec["platform"],
        "data_provenance": rec["data_provenance"],
        "split": split,
        "caption": rec["caption"] or "",
        "stored_hashtags": list(metrics.get("hashtags") or []),
        "published_at": rec["published_at"],
        "published_at_status": published_at_status(
            rec["published_at"], rec["platform"], exported_at
        ),
        "has_title": has_title(rec["caption"], metrics),
        "prose_group_id": rec["prose_group_id"],
        "prose_crosses_splits_all_posts": bool(rec["crosses_profile_splits"]),
        "label_status": rec["status"],
        "label_source": "imported" if rec["status"] == "imported_finalized" else "ai",
        # Before freeze prep: the C041 second-pass writer re-marked 341 imported rows as AI.
        "label_source_pre_freeze": _source(rec["pre_freeze_status"]),
        "annotation_run_id": rec["run_id"],
    }
    for dim, column in LABEL_COLUMNS.items():
        value = rec.get(column)
        row[dim] = list(value) if isinstance(value, list) else value
        row[f"{dim}_state"] = states[dim]["state"]
        row[f"{dim}_mask_reason"] = states[dim]["mask_reason"]
    return row


def add_dataset_prose_columns(rows: list[dict[str, Any]]) -> None:
    """Weights and overlap flags within THIS dataset (annotated posts only).

    sample_weight = 1/n within (prose group, split); empty prose gets weight 1 (its own group).
    prose_crosses_splits_dataset: the same prose is annotated in another split too.
    prose_seen_in_train: a validation/test post whose prose is also annotated in train.
    """
    sizes = Counter((r["prose_group_id"], r["split"]) for r in rows if r["prose_group_id"])
    splits_of: dict[str, set[str]] = {}
    for r in rows:
        if r["prose_group_id"]:
            splits_of.setdefault(r["prose_group_id"], set()).add(r["split"])
    for r in rows:
        g = r["prose_group_id"]
        r["sample_weight"] = 1.0 / sizes[(g, r["split"])] if g else 1.0
        r["prose_group_size_dataset"] = sizes[(g, r["split"])] if g else 1
        r["prose_crosses_splits_dataset"] = bool(g and len(splits_of[g]) > 1)
        r["prose_seen_in_train"] = bool(g and r["split"] != "train" and "train" in splits_of[g])


def build_rows(
    records: Iterable[Mapping[str, Any]], salt: bytes, exported_at: datetime
) -> list[dict[str, Any]]:
    rows = [build_row(r, salt, exported_at) for r in records]
    if len({r["post_id"] for r in rows}) != len(rows):
        raise DatasetBuildError("duplicate post_id")
    if FORBIDDEN_COLUMNS & set(rows[0] if rows else {}):
        raise DatasetBuildError("identifying column in dataset")
    add_dataset_prose_columns(rows)
    return rows
