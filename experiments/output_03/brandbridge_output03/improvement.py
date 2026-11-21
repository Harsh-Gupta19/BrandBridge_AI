"""One-round approval overlay and matched Validation comparison; Test never opened."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pyarrow.parquet as pq

from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.val_io import fingerprint

from .artifacts import atomic_json, csv_table, report
from .config import CLASSES
from .evaluation import bootstrap, evaluate


def apply_overlay(rows, path, output):
    """Require literal approved=true; preserve original targets and raw labels.

    Supervision eligibility cannot be created by an overlay. Frozen source files
    remain unchanged. A byte snapshot binds the approval decision to this run.
    """
    raw = Path(path).read_bytes()
    records = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    by_id = {r["post_id"]: r for r in rows}
    if len(by_id) != len(rows):
        raise ValueError("Duplicate source IDs for overlay")
    seen, applied, ignored = set(), [], 0
    result = [dict(r, original_target=r["target"]) for r in rows]
    result_by_id = {r["post_id"]: r for r in result}
    for record in records:
        identity = record.get("post_id")
        if not identity or identity in seen:
            raise ValueError("Missing/duplicate overlay post ID")
        seen.add(identity)
        # Refuse Test/quarantine IDs before inspecting their proposed labels.
        if identity not in by_id:
            raise ValueError("Overlay ID is outside safe Train/Validation population")
        if record.get("approved") not in ("true", "false"):
            raise ValueError("Overlay approved must be literal true or false")
        if record["approved"] == "false":
            ignored += 1
            continue
        row = result_by_id[identity]
        if (
            record.get("creator_id") != row["creator_id"]
            or record.get("split") != row["split"]
        ):
            raise ValueError("Overlay creator/split join conflict")
        if not row["primary"] or row["target"] is None or row["target"] == 4:
            raise ValueError(
                "Overlay cannot change reference eligibility or Unclear routing"
            )
        if record.get("original_language_group") != CLASSES[row["target"]]:
            raise ValueError("Overlay original label conflicts with source")
        corrected = record.get("reviewed_language_group")
        if corrected not in CLASSES[:4]:
            raise ValueError("Invalid approved overlay label")
        row["target"] = CLASSES.index(corrected)
        row["label_provenance"] = dict(
            row["label_provenance"],
            approved_overlay=True,
            original_target=record["original_language_group"],
            overlay_target=corrected,
            overlay_review_source=record.get("review_source"),
        )
        applied.append(
            {
                k: record[k]
                for k in [
                    "post_id",
                    "creator_id",
                    "split",
                    "original_language_group",
                    "reviewed_language_group",
                    "approved",
                ]
            }
        )
    output = Path(output)
    (output / "overlay_used.csv").write_bytes(raw)
    audit = {
        "rows": len(records),
        "approved_rows": len(applied),
        "ignored_unapproved": ignored,
        "approved_train": sum(r["split"] == "train" for r in applied),
        "approved_validation": sum(r["split"] == "validation" for r in applied),
        "overlay_sha256": digest(output / "overlay_used.csv"),
        "applied": applied,
        "selection_reference": "original",
        "originals_preserved": True,
        "database_writes": False,
    }
    atomic_json(output / "overlay_audit.json", audit)
    return result, audit


def reference_view(predictions, records, original):
    by_id = {r["post_id"]: r for r in records}
    result = []
    for prediction in predictions:
        row = by_id[prediction["post_id"]]
        target = (
            row.get("original_target", row["target"]) if original else row["target"]
        )
        result.append(
            dict(
                prediction,
                true_language_group=CLASSES[target] if target is not None else None,
            )
        )
    return result


def compare_previous(root, selected, rows, config, overlay_audit):
    previous = Path(config["reference_run"])
    old_fingerprints = json.loads((previous / "fingerprints.json").read_text())
    new_fingerprints = json.loads((Path(root) / "fingerprints.json").read_text())
    for key in ["membership", "components", "data", "workbook"]:
        if old_fingerprints[key] != new_fingerprints[key]:
            raise ValueError(
                "Source/split drift prevents a controlled comparison: " + key
            )
    previous_config = json.loads((previous / "resolved_config.json").read_text())
    # Read the previous selected Validation partition ONLY. No internal-Test file.
    old = pq.read_table(
        previous / "selected_predictions/predictions.parquet",
        filters=[("split", "=", "validation")],
    ).to_pylist()
    for row in old:
        for key in ["language_probs", "raw_language_probs", "script_shares"]:
            row[key] = dict(row[key] or [])
    if len({r["post_id"] for r in old}) != len(old):
        raise ValueError("Duplicate previous Validation predictions")
    old_by_id = {r["post_id"]: r for r in old}
    if set(old_by_id) != {r["post_id"] for r in selected}:
        raise ValueError("Previous/current Validation IDs differ")
    # No hidden relabelling or mask/population drift in the original comparison.
    current_original = reference_view(selected, rows, True)
    aligned_old = [old_by_id[r["post_id"]] for r in current_original]
    for a, b in zip(aligned_old, current_original, strict=True):
        if any(
            a[k] != b[k]
            for k in [
                "creator_id",
                "identity_component_id",
                "true_language_group",
                "primary_eligible",
            ]
        ):
            raise ValueError("Historical comparison population/label contract conflict")
    identity = {
        k: digest(previous / k)
        for k in [
            "fingerprints.json",
            "selection.json",
            "selected_predictions/predictions.parquet",
        ]
    }
    output = Path(root) / "comparison"
    output.mkdir()
    references = {}
    for view, original in [
        ("original", True),
        ("original_plus_approved_overlay", False),
    ]:
        current = reference_view(selected, rows, original)
        historical = reference_view(aligned_old, rows, original)
        metrics = evaluate(current, config)
        old_metrics = evaluate(historical, previous_config)
        subset = lambda ps: [
            r
            for r in ps
            if r["primary_eligible"] and r["true_language_group"] in CLASSES[:4]
        ]
        differences = {
            k: metrics[k] - old_metrics[k]
            if metrics[k] is not None and old_metrics[k] is not None
            else None
            for k in ["macro_f1", "accuracy"]
        }
        references[view] = {
            "current": metrics,
            "previous": old_metrics,
            "change": differences,
            "per_class_f1_change": {
                a["name"]: a["f1"] - b["f1"]
                for a, b in zip(
                    metrics["per_class"], old_metrics["per_class"], strict=True
                )
            },
            "paired_creator_bootstrap_difference": bootstrap(
                subset(current), config, subset(historical)
            ),
        }
        folder = output / view
        folder.mkdir()
        atomic_json(folder / "metrics.json", metrics)
        atomic_json(folder / "previous_metrics_same_reference.json", old_metrics)
        report(folder, metrics, "Output03 improvement round 1 — " + view)
        csv_table(
            folder / "confusion_rates_comparison.csv",
            [
                {
                    "direction": k,
                    "current": metrics["confusion_rates"][k]["rate"],
                    "previous": old_metrics["confusion_rates"][k]["rate"],
                    "denominator": metrics["confusion_rates"][k]["denominator"],
                }
                for k in metrics["confusion_rates"]
            ],
        )
    summary = {
        "reference_run": previous.name,
        "reference_artifact_hashes": identity,
        "overlay": overlay_audit,
        "views": references,
        "selection_reference": "original",
        "one_improvement_round": True,
        "test_accessed": False,
        "external_unseen_accessed": False,
        "caveat": "Validation-informed development; approved labels remain a separately reported reference, not independent human gold. Baseline and new predictions are scored against the SAME labels within each view.",
    }
    atomic_json(output / "comparison.json", summary)
    csv_table(
        output / "comparison.csv",
        [
            {
                "reference": view,
                "run": run,
                "macro_f1": info[run]["macro_f1"],
                "accuracy": info[run]["accuracy"],
                "n_eval": info[run]["n_eval"],
            }
            for view, info in references.items()
            for run in ["previous", "current"]
        ],
    )
    atomic_json(output / "identity.json", {"sha256": fingerprint(identity)})
    return summary
