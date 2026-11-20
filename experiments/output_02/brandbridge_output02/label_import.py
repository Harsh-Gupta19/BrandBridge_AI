"""Strict, traceable import of the local manual labeller's export."""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

from tools.commercial_intent_labelling.validation import validate_labels

from .config import CLASSES

MANUAL_CLASS_MAP = {name: name for name in CLASSES if name != "Affiliate / marketplace"}
MANUAL_CLASS_MAP["Affiliate-marketplace"] = "Affiliate / marketplace"


def import_labels(sheet: Path, source: Path, destination: Path) -> dict:
    """Preserve original fields; only the explicit affiliate spelling is mapped."""
    audit = validate_labels(sheet, source)
    if not audit["valid"]:
        raise ValueError(
            "Manual labels failed sheet validation: " + str(audit["errors"])
        )
    if destination.exists():
        raise ValueError("Refusing to overwrite an imported annotation version")
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    for row in rows:
        if not row["labeller"].strip():
            raise ValueError("Missing labeller identity")
        row["original_commercial_intent"] = row["commercial_intent"]
        row["commercial_intent"] = MANUAL_CLASS_MAP[row["commercial_intent"]]
    with destination.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=fields + ["original_commercial_intent"]
        )
        writer.writeheader()
        writer.writerows(rows)
    return dict(
        audit,
        class_map=MANUAL_CLASS_MAP,
        unsure_counts=dict(Counter(r["unsure"] for r in rows)),
        independent_review="not asserted; user-provided hand labels",
    )
