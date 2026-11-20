"""Labeller CSV validation only; label spelling is independent of model class aliases."""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from pathlib import Path

LABELS = ("Brand-sponsored", "Affiliate-marketplace", "Self-promotion", "Organic")
SHEET_COLUMNS = [
    "post_id",
    "creator_id",
    "platform",
    "split",
    "relabel_group",
    "caption",
    "hashtags",
    "commercial_intent_weak",
]
LABEL_COLUMNS = [
    "post_id",
    "commercial_intent",
    "unsure",
    "labeller",
    "relabel_group",
    "labelled_at",
]


def validate_labels(sheet: Path, labels: Path) -> dict:
    with sheet.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != SHEET_COLUMNS:
            raise ValueError("Labelling sheet columns/order do not match the contract")
        membership = {}
        totals = Counter()
        for row in reader:
            if not row["post_id"] or row["post_id"] in membership:
                raise ValueError("Duplicate/empty labelling-sheet post ID")
            membership[row["post_id"]] = row["relabel_group"]
            totals[row["relabel_group"]] += 1
    errors = []
    seen = set()
    progress = Counter()
    counts = defaultdict(Counter)
    with labels.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != LABEL_COLUMNS:
            raise ValueError(
                "Labels file columns/order do not match expected HTML export"
            )
        for number, row in enumerate(reader, 2):
            identity = row["post_id"]
            bad = []
            if identity not in membership:
                bad.append("post_id_not_in_labelling_sheet")
            if identity in seen:
                bad.append("duplicate_post_id")
            seen.add(identity)
            if row["commercial_intent"] not in LABELS:
                bad.append("invalid_commercial_intent")
            if row["unsure"] not in ("true", "false"):
                bad.append("invalid_unsure_boolean")
            group = membership.get(identity)
            if group is not None and row["relabel_group"] != group:
                bad.append("relabel_group_mismatch")
            if bad:
                errors.append({"csv_row": number, "reasons": bad})
                continue
            progress[group] += 1
            counts[group][row["commercial_intent"]] += 1
    return {
        "valid": not errors,
        "errors": errors,
        "labelled_valid_rows": sum(progress.values()),
        "sheet_rows": len(membership),
        "progress_by_group": {
            g: {
                "total": n,
                "labelled": progress[g],
                "remaining": n - progress[g],
                "class_counts": {label: counts[g][label] for label in LABELS},
            }
            for g, n in sorted(totals.items())
        },
    }
