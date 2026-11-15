"""Offline blind annotation page; only caption text and pseudonymous sample IDs."""

from __future__ import annotations

from pathlib import Path

from app.ml.evaluation.category_frozen_html import safe_json
from app.ml.inference.category_review.core import definitions

from .common import file_hash, json_verified, read_json, seal, verify_seal, write_verified


def build_page(package: Path, target: Path, *, policy_version="caption_only_single_reviewer_v1"):
    verify_seal(package)
    manifest = read_json(package / "sampling_manifest.json")
    records = read_json(package / "private_samples.json")
    defs = definitions()
    payload = {
        "cohort_id": manifest["cohort_id"],
        "source_sha256": file_hash(package / "private_samples.json"),
        "policy_version": policy_version,
        "rows": [{"row_id": r["row_id"], "caption": r["caption"]} for r in records],
        "labels": defs["original_23"]["definition"]["evaluation_labels"],
        "display_names": defs["original_23"]["definition"]["display_names"],
        "reduced_mapping": defs["reduced_12"]["definition"]["mapping"],
        "annotation_review_mode": "single_reviewer",
    }
    html = (
        Path(__file__)
        .with_name("annotation_page.html")
        .read_text()
        .replace("__PAYLOAD__", safe_json(payload))
    )
    write_verified(target / "annotate_captions.html", html)
    json_verified(
        target / "page_manifest.json",
        {
            "cohort_id": manifest["cohort_id"],
            "rows": len(records),
            "source_sampling_package": str(package),
            "private_source_sha256": payload["source_sha256"],
            "annotation_review_mode": "single_reviewer",
            "predictions_included": False,
            "database_labels_included": False,
            "html_sha256": file_hash(target / "annotate_captions.html"),
        },
    )
    seal(target)
    return {
        "page": str(target / "annotate_captions.html"),
        "rows": len(records),
        "model_inference": False,
        "saving": "Browser draft autosave plus explicit CSV/JSON download; optional user-selected CSV file when browser supports it",
    }
