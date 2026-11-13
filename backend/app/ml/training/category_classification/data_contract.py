"""Shared immutable-caption contract; file-byte hashes match Method 01 preparation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from app.ml.bbdata import check_no_leak
from app.ml.training.category_classification.dataset import load_dataset
from app.ml.training.category_classification.text import clean_caption


def verified_captions(
    path: Path, dataset_hash: str, split_hash: str
) -> tuple[pd.DataFrame, dict[str, Any], dict[str, Any]]:
    """Verify raw Parquet bytes, exact assignments and protected-data boundaries.

    The expected hashes are SHA-256 of dataset.parquet and split_manifest.parquet,
    NOT hashes of canonicalised records. Existing preparation hashes are reused.
    """
    frame, metadata, audit = load_dataset(path)
    if metadata["dataset_hash"] != dataset_hash or metadata["split_hash"] != split_hash:
        raise ValueError(
            "Expected immutable dataset/split fingerprints differ; stop, do not regenerate"
        )
    if frame.post_id.isna().any() or frame.post_id.duplicated().any():
        raise ValueError("Post IDs must be present and unique")
    if not frame.creator_role.eq("pool").all():
        raise ValueError("Protected or unknown creator role in snapshot")
    assignment = pd.read_parquet(path / "split_manifest.parquet")
    pd.testing.assert_frame_equal(frame[list(assignment.columns)], assignment)
    eligible = frame[frame.included].copy().sort_values("post_id").reset_index(drop=True)
    if len(eligible) != audit["eligible_posts"] or set(eligible.split) != {"Train", "Development"}:
        raise ValueError("Eligible record count or assignments changed")
    for key in ["category", "original_caption", "processed_caption", "creator_id", "group_id"]:
        if eligible[key].isna().any() or eligible[key].astype(str).str.strip().eq("").any():
            raise ValueError(f"Missing eligible {key}")
    if not eligible.original_caption.map(clean_caption).equals(eligible.processed_caption):
        raise ValueError("Shared caption cleaning differs from saved prepared text")
    labels = sorted(eligible.category.unique())
    if labels != audit["category_vocabulary"] or len(labels) != 23:
        raise ValueError("Original 23-category vocabulary/order must be preserved")
    train, development = [eligible[eligible.split.eq(s)] for s in ["Train", "Development"]]
    for key in ["post_id", "creator_id", "group_id", "identity_group", "caption_hash"]:
        if key in eligible:
            check_no_leak(train[key].dropna(), development[key].dropna(), key)
    for split, group in eligible.groupby("split"):
        if len(group) != audit["splits"][split]["posts"]:
            raise ValueError("Split membership/count differs from saved audit")
    return eligible, metadata, audit
