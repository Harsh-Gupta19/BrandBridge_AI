"""Stdlib-only (plus content_policy constants), pinned A+C asset integrity; no downloads or DB."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ...core import content_policy as policy


class Output01InitializationError(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def checked_manifest(root, expected_sha256):
    try:
        root = Path(root).resolve()
        if digest(root / "manifest.json") != expected_sha256:
            raise Output01InitializationError(
                "asset_manifest_mismatch", "Asset manifest differs from selected pinned identity."
            )
        m = json.loads((root / "manifest.json").read_text())
        if {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()} != set(m["files"]) | {
            "manifest.json"
        }:
            raise Output01InitializationError(
                "asset_file_set_mismatch", "Missing or unlisted asset files."
            )
        for name, info in m["files"].items():
            p = (root / name).resolve()
            if (
                not p.is_relative_to(root)
                or p.stat().st_size != info["bytes"]
                or digest(p) != info["sha256"]
            ):
                raise Output01InitializationError(
                    "asset_checksum_mismatch", f"Asset verification failed: {name}"
                )
        return m
    except Output01InitializationError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Output01InitializationError(
            "asset_missing_or_invalid",
            "Stage the complete verified bundle and encoder directories; no download fallback.",
        ) from exc


def selection_lock():
    try:
        return json.loads(Path(__file__).with_name("output01_ac_selection.json").read_text())
    except (OSError, ValueError) as exc:
        raise Output01InitializationError(
            "selection_lock_missing", "Install the reviewed A+C selection lock with the runtime."
        ) from exc


def model_version(lock=None):
    """The full registry identity of the selected bundle (release/workflow/bundle@manifest)."""
    lock = lock or selection_lock()
    return (
        lock["release"]
        + "/"
        + lock["workflow"]
        + "/"
        + lock["bundle_id"]
        + "@sha256:"
        + lock["bundle_manifest_sha256"]
    )


def verify_assets(bundle_root, encoder_root, *, lock=None):
    lock = lock or selection_lock()
    # The encoder pin lives in app.core.content_policy (shared with search and clusters).
    if lock.get("encoder_revision") != policy.ENCODER_REVISION:
        raise Output01InitializationError(
            "encoder_pin_mismatch", "Selection lock encoder differs from app.core.content_policy."
        )
    bm = checked_manifest(bundle_root, lock["bundle_manifest_sha256"])
    em = checked_manifest(encoder_root, lock["encoder_manifest_sha256"])
    try:
        c = json.loads((Path(bundle_root) / "bundle.json").read_text())
        taxonomy = json.loads((Path(bundle_root) / "taxonomy.json").read_text())
        pre = json.loads((Path(bundle_root) / "preprocessing.json").read_text())
        ref = json.loads((Path(encoder_root) / "encoder_reference.json").read_text())
        if (
            ref != c["encoder_reference"]
            or ref.get("model_id") != policy.ENCODER_NAME
            or ref["encoder_revision"] != lock["encoder_revision"]
            or ref["tokenizer_revision"] != lock["encoder_revision"]
        ):
            raise ValueError("encoder identity mismatch")
        if (
            c["type"] != "matching_trunk_per_head_mlp_v1"
            or c["taxonomy_version"] != "v1.0"
            or taxonomy["display_version"] != "v1.0"
            or c["annotation_policy"] != lock["annotation_policy"]
        ):
            raise ValueError("wrong contract")
        if {h: len(v) for h, v in c["labels"].items()} != {
            "category": 14,
            "subcategory": 74,
            "subject_tags": 90,
            "editorial_format": 16,
            "intent": 7,
        }:
            raise ValueError("wrong label dimensions")
        if set(map(int, c["models"])) != {5, 9, 15, 18} or len(c["models"]) != 4:
            raise ValueError("wrong checkpoint set")
        used = set()
        for h, e in lock["head_epochs_zero_based"].items():
            head = c["heads"][h]
            model = c["models"][str(e)]
            if (
                head["epoch_zero_based"] != e
                or head["matching_trunk_epoch"] != e
                or head["epoch_display"] != e + 1
                or head["model_file"] != model["file"]
            ):
                raise ValueError("head/trunk mapping mismatch")
            if model["sha256"] != bm["files"][model["file"]]["sha256"]:
                raise ValueError("model hash differs")
            if h in ("subcategory", "subject_tags") and head["category_parent_epoch"] != 18:
                raise ValueError("wrong category parent model")
            used.add(e)
        if used != {5, 9, 15, 18} or not all(c["available"].values()):
            raise ValueError("unavailable heads")
        suppressed = c["thresholds"]["_suppressed_subject_tag_ids"]
        if (
            len(suppressed) != 47
            or set(suppressed) != set(lock["suppressed_tags"])
            or len(set(suppressed)) != 47
        ):
            raise ValueError("suppression mismatch")
        for h, n in [("subject_tags", 90), ("editorial_format", 16)]:
            vals = c["thresholds"][h]
            if len(vals) != n or any(type(v) not in (float, int) or not 0 < v <= 1 for v in vals):
                raise ValueError("invalid thresholds")
        if c["embedding_contract"] != {
            "dimension": 384,
            "dtype": "float32",
            "max_length": 128,
            "encoder_frozen": True,
        }:
            raise ValueError("embedding contract mismatch")
        indexes = {
            "category": "category",
            "subcategory": "subcategory",
            "subject_tags": "subject_tag",
            "editorial_format": "editorial_format",
            "intent": "intent",
        }
        for h, k in indexes.items():
            if c["labels"][h] != [x["id"] for x in taxonomy["label_indexes"][k]]:
                raise ValueError("label order mismatch")
        terms = {(t["kind"], t["id"]): t for t in taxonomy["terms"]}
        for h, k in [("subcategory", "subcategory"), ("subject_tags", "subject_tag")]:
            expected = [
                -1
                if terms[(k, label)]["parent_id"] is None
                else c["labels"]["category"].index(terms[(k, label)]["parent_id"])
                for label in c["labels"][h]
            ]
            if c["parents"][h] != expected:
                raise ValueError("taxonomy ownership mismatch")
        if pre["version"] != lock["preprocessing_version"] or not pre["input_template"].startswith(
            "query: "
        ):
            raise ValueError("wrong preprocessing")
        return {
            "config": c,
            "taxonomy": taxonomy,
            "preprocessing": pre,
            "encoder_reference": ref,
            "bundle_manifest": bm,
            "encoder_manifest": em,
            "model_version": model_version(lock),
        }
    except (KeyError, ValueError, TypeError, OSError) as exc:
        raise Output01InitializationError(
            "asset_contract_mismatch", f"A+C asset contract is invalid: {type(exc).__name__}."
        ) from exc
