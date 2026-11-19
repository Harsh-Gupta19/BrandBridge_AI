"""Paired same-population comparisons and immutable validation-selected bundles."""

from __future__ import annotations

import html
import json
import zipfile
from pathlib import Path

import numpy as np

from .embedding_cache import atomic_json, publish
from .reader import digest
from .schema import HEADS
from .val_bootstrap import interval
from .val_io import copy_sealed, csv_file, event, fingerprint, seal, verified
from .val_predictions import read_predictions


def aligned_reports(report_a, report_b):
    a, b = Path(report_a), Path(report_b)
    verified(a)
    verified(b)
    info_a = json.loads((a / "run_info.json").read_text())
    info_b = json.loads((b / "run_info.json").read_text())
    if info_a["protocol"]["protocol"] != info_b["protocol"]["protocol"]:
        raise ValueError("metric/report contracts differ")
    left = read_predictions(info_a["prediction_directory"])
    right = read_predictions(info_b["prediction_directory"])
    da, _pa, _, _, ca, _ = left
    db, _pb, _, _, cb, _ = right
    for key in (
        "references",
        "annotation_contract_sha256",
        "preprocessing_sha256",
        "split_membership_sha256",
        "taxonomy_sha256",
    ):
        if ca["source"][key] != cb["source"][key]:
            raise ValueError(
                "different source/split/taxonomy/annotation population; no paired comparison"
            )
    if ca["labels"] != cb["labels"] or ca["parents"] != cb["parents"]:
        raise ValueError("different taxonomy order/ownership")
    lookup = {r["post_id"]: i for i, r in enumerate(db["rows"])}
    if set(lookup) != {r["post_id"] for r in da["rows"]}:
        raise ValueError(
            "paired intervals require aligned row-level predictions; aggregate JSON is insufficient"
        )
    order = np.array([lookup[r["post_id"]] for r in da["rows"]])
    for key in ("y", "mask", "eligible", "human", "weak", "cleaner"):
        if any(not np.array_equal(da[key][h], db[key][h][order]) for h in HEADS):
            raise ValueError("different target/mask/provenance metric populations")
    for i, row in enumerate(da["rows"]):
        other = db["rows"][order[i]]
        if any(
            row[k] != other[k]
            for k in (
                "creator_id",
                "identity_component_id",
                "language",
                "original_hashtags_present",
                "word_bucket",
            )
        ):
            raise ValueError("different creator/component/breakdown metadata")
    return a, b, info_a, info_b, ca, cb


def compare_reports(report_a, report_b, local_root, output_root):
    from .val_io import separate_outputs

    separate_outputs(local_root, output_root, [report_a, report_b])
    try:
        a, b, ia, ib, _ca, _cb = aligned_reports(report_a, report_b)
        ma = json.loads((a / "metrics_val.json").read_text())
        mb = json.loads((b / "metrics_val.json").read_text())
        ba = json.loads((a / "bootstrap.json").read_text())
        bb = json.loads((b / "bootstrap.json").read_text())
        if ba["design"] != bb["design"]:
            raise ValueError(
                "bootstrap pairing requires identical groups/order/draws/seed"
            )
        va = np.load(a / "bootstrap_replicates.npz", allow_pickle=False)
        vb = np.load(b / "bootstrap_replicates.npz", allow_pickle=False)
        differences = {}
        for h in (*HEADS, "selection_score"):
            x = (
                ma["selection_score"]
                if h == "selection_score"
                else ma["heads"][h]["metrics"]["primary"]
            )
            y = (
                mb["selection_score"]
                if h == "selection_score"
                else mb["heads"][h]["metrics"]["primary"]
            )
            ci = interval(vb[h] - va[h], ba.get("coverage", {}).get(h))
            if h == "selection_score" and (
                ba["intervals"][h]["caveats"] or bb["intervals"][h]["caveats"]
            ):
                ci["caveats"].append(
                    "combined interval inherits head coverage limitations"
                )
            differences[h] = {
                "left": x,
                "right": y,
                "right_minus_left": y - x if x is not None and y is not None else None,
                "paired_95_interval": ci,
            }
        source = {
            "left_report_sha256": digest(a / "manifest.json"),
            "right_report_sha256": digest(b / "manifest.json"),
            "protocol": ia["protocol"]["protocol"],
        }
        ident = fingerprint(source)
        destination = Path(output_root) / "comparisons" / ident[:24]
        if destination.exists():
            verified(destination)
            return destination
        local = Path(local_root) / ("compare_" + ident[:24])
        local.mkdir(parents=True, exist_ok=False)
        score = differences["selection_score"]
        ci = score["paired_95_interval"]
        overlap = ci["lower"] is not None and ci["lower"] <= 0 <= ci["upper"]
        comparison = {
            "left_run": ia["run_id"],
            "right_run": ib["run_id"],
            "left_report": str(a.resolve()),
            "right_report": str(b.resolve()),
            "source": source,
            "paired_design": ba["design"],
            "differences": differences,
            "near_tie": score["right_minus_left"] is not None
            and (abs(score["right_minus_left"]) < 0.01 or overlap),
            "uncertainty_unavailable": ci["lower"] is None,
            "interval_includes_zero": overlap,
            "ranking": "highest validation score after saved fitted thresholds, not significance testing",
            "test_evaluated": False,
        }
        atomic_json(local / "comparison.json", comparison)
        csv_file(
            local / "comparison.csv",
            [
                {
                    "head": h,
                    "left": v["left"],
                    "right": v["right"],
                    "right_minus_left": v["right_minus_left"],
                    "ci_lower": v["paired_95_interval"]["lower"],
                    "ci_upper": v["paired_95_interval"]["upper"],
                    "ci_reason": v["paired_95_interval"]["reason"],
                }
                for h, v in differences.items()
            ],
            [
                "head",
                "left",
                "right",
                "right_minus_left",
                "ci_lower",
                "ci_upper",
                "ci_reason",
            ],
        )
        (local / "summary.md").write_text(
            "# Validation comparison\n\n" + json.dumps(comparison, indent=2) + "\n"
        )
        (local / "comparison.html").write_text(
            '<!doctype html><meta charset="utf-8"><title>Validation comparison</title><h1>Paired Validation comparison</h1><pre style="white-space:pre-wrap">'
            + html.escape(json.dumps(comparison, ensure_ascii=False, indent=2))
            + "</pre>"
        )
        seal(local, {"kind": "paired_validation_comparison", "source": source})
        copy_sealed(local, destination)
        event(
            output_root,
            "comparison_completed",
            {
                "directory": str(destination),
                "manifest_sha256": digest(destination / "manifest.json"),
                "left_run": ia["run_id"],
                "right_run": ib["run_id"],
            },
        )
        return destination
    except Exception as exc:
        event(
            output_root,
            "comparison_failed",
            {
                "exception": type(exc).__name__,
                "message": str(exc)
                if isinstance(exc, ValueError)
                else "paired comparison failed; no aggregate-only interval inferred",
            },
        )
        raise


def _freeze_selected(comparison_root, local_root, output_root):
    comparison_root = Path(comparison_root)
    verified(comparison_root)
    comparison = json.loads((comparison_root / "comparison.json").read_text())
    reports = [Path(comparison[k]) for k in ("left_report", "right_report")]
    # Recheck the source/row populations; comparison cannot be replaced by aggregate JSON.
    aligned_reports(*reports)
    contenders = []
    for path in reports:
        verified(path)
        metrics = json.loads((path / "metrics_val.json").read_text())
        info = json.loads((path / "run_info.json").read_text())
        contenders.append(
            {
                "run_id": info["run_id"],
                "report": str(path.resolve()),
                "report_manifest_sha256": digest(path / "manifest.json"),
                "score": metrics["selection_score"],
                "selectable": metrics["selectable"],
                "failures": metrics["selection_failures"],
            }
        )
    valid = [v for v in contenders if v["selectable"] and v["score"] is not None]
    if not valid:
        event(
            output_root,
            "selection_blocked",
            {
                "contenders": contenders,
                "reason": "no complete hierarchy-valid candidate with all primary outputs",
            },
        )
        raise ValueError("no selectable complete validation bundle")
    winner = min(valid, key=lambda v: (-v["score"], v["run_id"]))
    report = Path(winner["report"])
    info = json.loads((report / "run_info.json").read_text())
    predictions = Path(info["prediction_directory"])
    verified(predictions)
    model_source = json.loads((predictions / "model_source.json").read_text())
    model = Path(model_source["source_artifacts"][model_source["model_filename"]])
    from .val_io import separate_outputs

    separate_outputs(
        local_root,
        output_root,
        [comparison_root, *reports, model_source.get("run_directory", model.parent)],
    )
    if digest(model) != model_source["model_sha256"]:
        raise ValueError("selected model artifact differs from reported predictions")
    identity = {
        "comparison_sha256": digest(comparison_root / "manifest.json"),
        "winner": winner,
        "model_sha256": digest(model),
        "thresholds_sha256": digest(report / "thresholds.json"),
    }
    selection_id = "validation_selected_" + fingerprint(identity)[:24]
    destination = Path(output_root) / "selected_bundles" / selection_id
    if destination.exists():
        verified(destination)
        return destination
    local = Path(local_root) / selection_id
    local.mkdir(parents=True, exist_ok=False)
    publish(model, local / model.name)
    publish(report / "thresholds.json", local / "thresholds.json")
    publish(report / "config.json", local / "config.json")
    publish(predictions / "taxonomy.json", local / "taxonomy.json")
    # Canonical module paths for constant estimators and MLP state-dict architecture.
    names = (
        "__init__.py",
        "schema.py",
        "reader.py",
        "embedding_cache.py",
        "head_data.py",
        "head_baselines.py",
        "head_hierarchy.py",
        "head_metrics.py",
        "head_mlp.py",
        "head_training.py",
        "head_predict.py",
        "head_cli.py",
    )
    with zipfile.ZipFile(
        local / "inference_code.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for name in names:
            z.write(Path(__file__).parent / name, "brandbridge_output01/" + name)
    selected = {
        "selection_id": selection_id,
        "role": "selected_by_post_threshold_validation_point_score",
        "winner": winner,
        "all_contenders": contenders,
        "comparison": comparison,
        "identity": identity,
        "source_binding": json.loads((predictions / "run_binding.json").read_text()),
        "validation_identity": json.loads((predictions / "contract.json").read_text())[
            "source"
        ],
        "training_model_generation": model_source,
        "near_tie_or_uncertainty_caveat": comparison["near_tie"]
        or comparison["uncertainty_unavailable"],
        "historical_roles_preserved": True,
        "test_evaluated": False,
        "model_changed": False,
        "thresholds_refitted": False,
    }
    atomic_json(local / "selection_manifest.json", selected)
    seal(local, {"kind": "frozen_validation_selected_bundle", "identity": identity})
    copy_sealed(local, destination)
    event(
        output_root,
        "bundle_selected",
        {
            "selection_id": selection_id,
            "winner": winner,
            "contenders": contenders,
            "directory": str(destination),
            "manifest_sha256": digest(destination / "manifest.json"),
            "historical_roles_preserved": True,
        },
    )
    return destination


def freeze_selected(comparison_root, local_root, output_root):
    from .val_io import separate_outputs

    separate_outputs(local_root, output_root, [comparison_root])
    try:
        return _freeze_selected(comparison_root, local_root, output_root)
    except Exception as exc:
        if not (
            isinstance(exc, ValueError)
            and str(exc).startswith("validation outputs must remain separate")
        ):
            event(
                output_root,
                "selection_failed",
                {
                    "exception": type(exc).__name__,
                    "message": str(exc)
                    if isinstance(exc, ValueError)
                    else "bundle freeze failed; no failed candidate hidden",
                },
            )
        raise
