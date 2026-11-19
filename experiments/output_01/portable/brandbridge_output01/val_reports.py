"""CPU-only saved-prediction reports: safe HTML, CSV, JSON, PNG and cached CIs."""

from __future__ import annotations

import base64
import html
import json
from pathlib import Path

import numpy as np

from .embedding_cache import atomic_json, publish
from .reader import digest
from .schema import HEADS
from .val_bootstrap import bootstrap
from .val_io import copy_sealed, csv_file, event, fingerprint, seal, verified
from .val_metrics import METRIC_CONTRACT, breakdowns, compute_metrics
from .val_predictions import read_predictions


def metric_protocol():
    return {
        "contract": METRIC_CONTRACT,
        "implementation": {
            name: digest(Path(__file__).parent / name)
            for name in ("val_metrics.py", "val_bootstrap.py", "val_reports.py")
        },
    }


def confusion_exports(root, h, head, labels):
    if head["confusion_counts"] is None:
        atomic_json(
            root / ("confusion_" + h + "_unavailable.json"),
            {"reason": head["reason"], "n_eval": head["n_eval"]},
        )
        return None
    counts = np.array(head["confusion_counts"])
    norm = np.array(head["confusion_row_normalized"])
    columns = [*labels, "NO_VALID_PREDICTION"]
    for name, matrix in [("counts", counts), ("row_normalized", norm)]:
        csv_file(
            root / f"confusion_{h}_{name}.csv",
            [
                {
                    "truth": label,
                    **{columns[j]: matrix[i, j].item() for j in range(len(columns))},
                }
                for i, label in enumerate(labels)
            ],
            ["truth", *columns],
        )
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    support = counts.sum(axis=1)
    order = (
        sorted(range(len(labels)), key=lambda i: (-support[i], labels[i]))[:30]
        if h == "subcategory"
        else list(range(len(labels)))
    )
    figure, ax = plt.subplots(
        figsize=(max(6, len(order) * 0.3), max(5, len(order) * 0.3))
    )
    image = ax.imshow(norm[np.ix_(order, order)], vmin=0, vmax=1, cmap="Blues")
    figure.colorbar(image, ax=ax)
    ax.set_xticks(
        range(len(order)), [labels[i] for i in order], rotation=90, fontsize=6
    )
    ax.set_yticks(range(len(order)), [labels[i] for i in order], fontsize=6)
    ax.set_xlabel("Predicted")
    ax.set_ylabel("True")
    ax.set_title(
        h
        + " — row-normalized"
        + (" / top30 Validation-support display only" if h == "subcategory" else "")
    )
    figure.tight_layout()
    path = root / ("confusion_" + h + ".png")
    figure.savefig(path, dpi=130)
    plt.close(figure)
    return path


def _generate_report(
    predictions_root, local_root, output_root, *, resamples=1000, seed=42
):
    if resamples != 1000 or seed != 42:
        raise ValueError("final report contract requires bootstrap1000 seed42")
    source = Path(predictions_root)
    data, p, oracle, _pred, contract, _source_manifest = read_predictions(source)
    identity = {
        "prediction_manifest_sha256": digest(source / "manifest.json"),
        "protocol": metric_protocol(),
        "resamples": resamples,
        "seed": seed,
    }
    report_id = contract["source"]["run_id"] + "_" + fingerprint(identity)[:12]
    destination = Path(output_root) / "reports" / report_id
    if destination.exists():
        verified(destination)
        return destination
    local = Path(local_root) / report_id
    local.mkdir(parents=True, exist_ok=True)
    try:
        metrics = compute_metrics(data, p, contract)
        metrics["strata"] = {
            name: compute_metrics(data, p, contract, population=name)
            for name in (
                "human_reviewed",
                "non_human_reference",
                "weak_reference",
                "nonweak_proxy",
                "cleaner_proxy",
            )
        }
        metrics["oracle_parent_secondary"] = compute_metrics(data, oracle, contract)
        metrics["oracle_parent_secondary"]["role"] = (
            "oracle true-parent diagnostic only; not selection"
        )
        bootstrap_marker = local / "bootstrap_complete.json"
        if bootstrap_marker.exists():
            cached = json.loads(bootstrap_marker.read_text())
            if cached["identity"] != identity or any(
                digest(local / name) != value for name, value in cached["files"].items()
            ):
                raise ValueError("bootstrap cache contract/checksum mismatch")
            ci = json.loads((local / "bootstrap.json").read_text())
        else:
            ci, replicates = bootstrap(data, p, contract, resamples, seed)
            atomic_json(local / "bootstrap.json", ci)
            import os

            temporary = local / "bootstrap_replicates.partial.npz"
            with temporary.open("wb") as stream:
                np.savez_compressed(stream, **replicates)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, local / "bootstrap_replicates.npz")
            atomic_json(
                bootstrap_marker,
                {
                    "identity": identity,
                    "files": {
                        name: digest(local / name)
                        for name in ("bootstrap.json", "bootstrap_replicates.npz")
                    },
                },
            )
        metrics["bootstrap"] = ci
        structural = metrics["structural_audit"]
        failures = []
        for name in (
            "subcategory_invalid",
            "tag_invalid",
            "invalid_tag_probability_entries",
            "invalid_subcategory_probability_entries",
            "invalid_single_probability_rows",
            "styles_over2",
            "missing_category_outputs",
            "missing_subcategory_outputs",
            "missing_intent_outputs",
        ):
            if structural[name]:
                failures.append(name)
        if metrics["selection_score"] is None:
            failures.append("missing_primary_metric")
        if any(not v for v in contract["available"].values()):
            failures.append("unavailable_primary_head")
        historical = (
            json.loads((source / "historical_selection.json").read_text())
            if (source / "historical_selection.json").exists()
            else {}
        )
        old = historical.get("post_threshold_score")
        delta = (
            metrics["selection_score"] - old
            if old is not None and metrics["selection_score"] is not None
            else None
        )
        metrics["historical_selection"] = {
            "checkpoint_fixed_0_5_score": historical.get("checkpoint_fixed_0_5_score"),
            "post_threshold_score": old,
            "historical_population": historical.get("selection_population"),
            "current_minus_historical_score": delta,
            "historical_file_preserved": True,
            "note": "CPU-recovered probabilities may differ at numerical boundaries; all-known eligible vs historical population is explicit; no threshold retuning",
        }
        metrics["selectable"] = not failures
        metrics["selection_failures"] = failures
        metrics["count_reconciliation"] = {
            "prediction_rows": len(data["rows"]),
            "per_head_eligible": {h: int(v.sum()) for h, v in data["eligible"].items()},
            "per_head_report_n_eval": {h: metrics["heads"][h]["n_eval"] for h in HEADS},
            "gate_rows_in_package": 0,
            "gate_scope": "preexcluded gates remain in local Step3 quarantine; not inferred absent in full original data",
        }
        if (
            metrics["count_reconciliation"]["per_head_eligible"]
            != metrics["count_reconciliation"]["per_head_report_n_eval"]
        ):
            raise ValueError("head counts failed reconciliation")
        atomic_json(local / "metrics_val.json", metrics)
        atomic_json(local / "metric_contract.json", identity)
        atomic_json(local / "thresholds.json", contract["thresholds"])
        atomic_json(
            local / "config.json",
            json.loads((source / "run_binding.json").read_text()).get("config", {})
            if (source / "run_binding.json").exists()
            else {},
        )
        import yaml

        (local / "config.yaml").write_text(
            yaml.safe_dump(
                json.loads((local / "config.json").read_text()), sort_keys=False
            )
        )
        source_timings = (
            json.loads((source / "model_source.json").read_text())
            if (source / "model_source.json").exists()
            else {}
        )
        atomic_json(
            local / "run_info.json",
            {
                "run_id": contract["source"]["run_id"],
                "model_kind": contract["source"]["kind"],
                "source": contract["source"],
                "prediction_directory": str(source.resolve()),
                "source_manifest_sha256": digest(source / "manifest.json"),
                "protocol": identity,
                "cpu_only": True,
                "timings": {
                    "cpu_recovery_seconds": source_timings.get("inference_seconds"),
                    "cpu_recovery_timing_scope": "model loading, CPU prediction and persistence; not original GPU inference",
                    "training_seconds": None,
                    "embedding_seconds": None,
                    "unavailable_reason": "original Step5 training/cache artifacts did not persist these timings",
                },
                "test_evaluated": False,
                "review_probability_threshold": 0.5,
                "review_calibrated": False,
            },
        )
        plots = []
        for h in HEADS:
            head = metrics["heads"][h]
            csv_file(
                local / ("per_class_" + h + ".csv"),
                head["per_label"],
                [
                    "label",
                    "precision",
                    "recall",
                    "f1",
                    "support",
                    "creator_support",
                    "component_support",
                    "n_observed",
                    "threshold",
                    "reason",
                ],
            )
            if h not in ("subject_tags", "editorial_format"):
                path = confusion_exports(local, h, head, data["labels"][h])
                if path:
                    plots.append(path)
        cells = breakdowns(data, p, contract)
        atomic_json(local / "breakdowns.json", cells)
        csv_file(
            local / "breakdowns.csv",
            [
                {
                    **row,
                    "class_support": json.dumps(row["class_support"], sort_keys=True),
                }
                for row in cells
            ],
            [
                "axis",
                "value",
                "head",
                "n_eval",
                "creators",
                "components",
                "primary",
                "reason",
                "class_support",
            ],
        )
        # Original captions are never copied to HTML or report text.
        publish(source / "predictions_val.parquet", local / "predictions_val.parquet")
        summary = [
            "# Validation report — " + contract["source"]["run_id"],
            "",
            "Reference population: all known eligible rows per head; provenance strata are separate. These are not human-gold results without head-specific review evidence.",
            "",
            f"Selection score after fixed saved thresholds: {metrics['selection_score']}. Selectable: {metrics['selectable']}.",
            "",
            "| Head | Primary F1 | n_eval | Creators | Components |",
            "|---|---:|---:|---:|---:|",
        ]
        for h in HEADS:
            v = metrics["heads"][h]
            summary.append(
                f"| {h} | {v['metrics']['primary']} | {v['n_eval']} | {v['n_creators']} | {v['n_components']} |"
            )
        summary.extend(["", "## Supported-label and language diagnostics", ""])
        for h in HEADS:
            supported = [
                row
                for row in metrics["heads"][h]["per_label"]
                if row["support"] >= 10 and row["f1"] is not None
            ]
            worst = sorted(supported, key=lambda row: (row["f1"], row["label"]))[:5]
            summary.append(
                h
                + " — lowest F1 among Validation support>=10: "
                + "; ".join(
                    html.escape(row["label"]) + ": " + str(round(row["f1"], 4))
                    for row in worst
                )
            )
        for h in HEADS:
            language_cells = [
                row
                for row in cells
                if row["axis"] == "language"
                and row["head"] == h
                and row["primary"] is not None
            ]
            summary.append(
                h
                + " — supplied-language primary metrics (n>=30): "
                + "; ".join(
                    html.escape(row["value"]) + ": " + str(round(row["primary"], 4))
                    for row in language_cells
                )
            )
        summary.extend(
            [
                "",
                "Review flag <0.50 is uncalibrated and was not tuned. Structural consistency is a constraint check, not performance. All bootstrap intervals are conditional on observed Validation coverage; inspect caveats.",
                "",
                "Historical roles/scores and all contenders remain preserved; internal/external Test was not evaluated.",
                "",
                f"Selection failures: {failures}.",
                "",
                "See per-class tables, full confusion CSVs (subcategory display only top30), provenance strata, breakdowns and bootstrap artifacts.",
            ]
        )
        (local / "summary.md").write_text("\n".join(summary) + "\n")
        body = [
            '<!doctype html><html><head><meta charset="utf-8"><title>Output 01 Validation</title><style>body{font:15px system-ui;max-width:1150px;margin:30px auto;padding:20px}table{border-collapse:collapse}td,th{padding:7px;border:1px solid #ccc}pre{white-space:pre-wrap;overflow-wrap:anywhere}img{max-width:100%}</style></head><body>',
            "<h1>" + html.escape(contract["source"]["run_id"]) + "</h1>",
            "<p>Validation only. Saved thresholds; no encoder, fitting, Test scoring or calibrated review claim.</p>",
            "<h2>Summary</h2><pre>" + html.escape("\n".join(summary)) + "</pre>",
            "<h2>Metrics and provenance</h2><pre>"
            + html.escape(json.dumps(metrics, ensure_ascii=False, indent=2))
            + "</pre>",
            "<h2>Breakdowns (n&lt;30 marked unavailable)</h2><pre>"
            + html.escape(json.dumps(cells, ensure_ascii=False, indent=2))
            + "</pre>",
        ]
        for image in plots:
            body.append(
                '<img alt="'
                + html.escape(image.stem, quote=True)
                + '" src="data:image/png;base64,'
                + base64.b64encode(image.read_bytes()).decode()
                + '">'
            )
        body.append("</body></html>")
        (local / "report.html").write_text("\n".join(body))
        atomic_json(
            local / "logs.json",
            {
                "events": [
                    "saved predictions verified",
                    "counts reconciled",
                    "metrics generated",
                    "bootstrap1000 computed once",
                    "HTML safely escaped",
                ],
                "failures": failures,
                "training_or_test_scoring": False,
            },
        )
        seal(
            local,
            {
                "kind": "validation_report",
                "identity": identity,
                "run_id": contract["source"]["run_id"],
                "prediction_source": str(source.resolve()),
            },
        )
        copy_sealed(local, destination)
        event(
            output_root,
            "report_completed",
            {
                "run_id": contract["source"]["run_id"],
                "report_id": report_id,
                "directory": str(destination),
                "manifest_sha256": digest(destination / "manifest.json"),
                "score": metrics["selection_score"],
                "selectable": metrics["selectable"],
                "failures": failures,
            },
        )
        leaderboard(output_root)
        return destination
    except Exception as exc:
        event(
            output_root,
            "report_failed",
            {
                "run_id": contract["source"]["run_id"],
                "exception": type(exc).__name__,
                "message": str(exc)
                if isinstance(exc, ValueError)
                else "CPU report regeneration failed; no failed run hidden",
            },
        )
        exc._validation_event_recorded = True
        raise


def leaderboard(root):
    completed = {}
    failed = []
    for path in sorted((Path(root) / "events").glob("*.json")):
        item = json.loads(path.read_text())
        if item["event"] == "report_completed":
            completed[item["details"]["report_id"]] = item["details"]
        elif item["event"] == "report_failed":
            failed.append((path.stem, item["details"]))
    fields = [
        "run_id",
        "report_id",
        "status",
        "population",
        "model_kind",
        "dataset_manifest_sha256",
        "taxonomy_sha256",
        "annotation_contract_sha256",
        "split_membership_sha256",
        "preprocessing_sha256",
        "validation_cache_id",
        "validation_selection_score",
        "selectable",
        "failure_reasons",
        "report_manifest_sha256",
        "subcategory_consistency",
        "tag_out_of_category_rate",
        "test_score",
    ]
    for h in HEADS:
        fields.extend([h + "_primary", h + "_ci_lower", h + "_ci_upper", h + "_test"])
    rows = []
    for ident, v in sorted(completed.items()):
        row = {
            "run_id": v["run_id"],
            "report_id": ident,
            "status": "complete",
            "population": "all_eligible_reference",
            "validation_selection_score": v["score"],
            "selectable": v["selectable"],
            "failure_reasons": ";".join(v["failures"]),
            "report_manifest_sha256": v["manifest_sha256"],
            "test_score": None,
        }
        try:
            directory = Path(v["directory"])
            verified(directory)
            if digest(directory / "manifest.json") != v["manifest_sha256"]:
                raise ValueError("event/report hash mismatch")
            metrics = json.loads((directory / "metrics_val.json").read_text())
            info = json.loads((directory / "run_info.json").read_text())
            source = info["source"]
            row.update(
                model_kind=info["model_kind"],
                dataset_manifest_sha256=source["references"].get(
                    "package_manifest_sha256"
                ),
                taxonomy_sha256=source["taxonomy_sha256"],
                annotation_contract_sha256=source["annotation_contract_sha256"],
                split_membership_sha256=source["split_membership_sha256"],
                preprocessing_sha256=source["preprocessing_sha256"],
                validation_cache_id=source["references"]
                .get("validation", {})
                .get("cache_id"),
            )
            for h in HEADS:
                ci = metrics["bootstrap"]["intervals"][h]
                row.update(
                    {
                        h + "_primary": metrics["heads"][h]["metrics"]["primary"],
                        h + "_ci_lower": ci["lower"],
                        h + "_ci_upper": ci["upper"],
                        h + "_test": None,
                    }
                )
            row["subcategory_consistency"] = metrics["heads"]["subcategory"]["metrics"][
                "structural_consistency"
            ]
            row["tag_out_of_category_rate"] = metrics["heads"]["subject_tags"][
                "metrics"
            ]["out_of_category_rate"]
        except (OSError, ValueError, KeyError):
            row.update(
                status="unavailable_artifacts",
                selectable=False,
                validation_selection_score=None,
                failure_reasons="recorded report missing/corrupt; historical event retained",
            )
        rows.append(row)
    for ident, v in failed:
        rows.append(
            {
                "run_id": v.get("run_id"),
                "report_id": ident,
                "status": "failed",
                "selectable": False,
                "failure_reasons": v.get("message"),
                "validation_selection_score": None,
                "test_score": None,
            }
        )
    csv_file(Path(root) / "leaderboard.csv", rows, fields)


def generate_report(
    predictions_root, local_root, output_root, *, resamples=1000, seed=42
):
    from .val_io import separate_outputs

    separate_outputs(local_root, output_root, [predictions_root])
    try:
        return _generate_report(
            predictions_root, local_root, output_root, resamples=resamples, seed=seed
        )
    except Exception as exc:
        if not getattr(exc, "_validation_event_recorded", False):
            event(
                output_root,
                "report_failed",
                {
                    "run_id": Path(predictions_root).name,
                    "exception": type(exc).__name__,
                    "message": str(exc)
                    if isinstance(exc, ValueError)
                    else "saved-prediction report preflight failed",
                },
            )
        raise
