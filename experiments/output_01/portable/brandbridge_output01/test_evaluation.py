"""Guarded internal Test inference, contract-bound incremental predictions and reports."""

from __future__ import annotations

import base64
import html
import importlib.metadata
import json
import os
import platform
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .embedding_cache import atomic_json, publish, validate_vectors
from .head_data import prepare_targets, taxonomy_info
from .head_hierarchy import constrain
from .preprocessing import prepare, sha
from .reader import digest
from .schema import HEADS
from .test_contract import require_launch, validate_sources
from .val_bootstrap import bootstrap
from .val_io import event, fingerprint, seal, separate_outputs, verified
from .val_metrics import breakdowns, compute_metrics
from .val_predictions import persist_predictions
from .val_reports import confusion_exports


def prepare_test_targets(rows, taxonomy):
    """Reuse immutable head target validator, retaining actual Test membership.

    The old head validator explicitly accepts only Train/validation. A temporary
    validation view invokes its eval-mask branch; source rows and all exported
    memberships remain Test. No training path or eligibility flag is changed.
    """
    if any(
        r["split"] != "test" or any(r[h + "_train_eligible"] for h in HEADS)
        for r in rows
    ):
        raise ValueError("Test split/training eligibility mismatch")
    view = [{**r, "split": "validation"} for r in rows]
    data = prepare_targets(view, taxonomy, "validation")
    data["rows"], data["split"] = rows, "test"
    return data


def sync_file(source, destination):
    """Resume only missing/identical files; never overwrite a completed different file."""
    source, destination = Path(source), Path(destination)
    if destination.exists():
        if digest(source) != digest(destination):
            raise ValueError("preserved output differs; use a new evaluation identity")
    else:
        publish(source, destination)


def save_npz(path, values):
    temporary = Path(path).with_suffix(".partial.npz")
    with temporary.open("wb") as f:
        np.savez_compressed(f, **values)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)


def predict_chunks(
    rows, policy, binding, backend, predict, local, remote, *, resume=False
):
    """Only marker-verified chunks count; labels never feed encoder/predict callable."""
    local, remote = Path(local), Path(remote)
    expected = fingerprint(binding)
    job = remote / "evaluation_job.json"
    if job.exists():
        if json.loads(job.read_text()) != binding:
            raise ValueError("resume contract mismatch")
        if not resume and not (remote / "manifest.json").exists():
            raise ValueError("unfinished evaluation exists; explicit resume required")
    else:
        if resume:
            raise ValueError("resume requested without original evaluation contract")
        atomic_json(local / "evaluation_job.json", binding)
        sync_file(local / "evaluation_job.json", job)
    local.mkdir(parents=True, exist_ok=True)
    parts = {h: [] for h in HEADS}
    lengths = []
    width = policy["chunk_rows"]
    for offset in range(0, len(rows), width):
        chunk = rows[offset : offset + width]
        prefix = f"chunks/{offset:08d}"
        marker = remote / (prefix + ".complete.json")
        path = remote / (prefix + ".npz")
        order = fingerprint([(r["post_id"], r["input_hash"]) for r in chunk])
        if marker.exists():
            meta = json.loads(marker.read_text())
            if (
                meta["binding_sha256"] != expected
                or meta["order_sha256"] != order
                or meta["sha256"] != digest(path)
            ):
                raise ValueError("completed Test chunk contract/hash mismatch")
            with np.load(path, allow_pickle=False) as f:
                values = {k: f[k].copy() for k in f.files}
        else:
            if path.exists():
                raise ValueError(
                    "uncommitted Test chunk exists; preserve it and start a new output directory or restore its verified marker"
                )
            texts = [r["model_text"] for r in chunk]
            lens = np.asarray(backend.lengths(texts), np.int64)
            vectors = []
            for start in range(0, len(texts), policy["batch_size"]):
                x = np.asarray(
                    backend.encode(texts[start : start + policy["batch_size"]])
                )
                validate_vectors(x, len(texts[start : start + policy["batch_size"]]))
                vectors.append(x)
            x = np.concatenate(vectors)
            values = {**predict(x), "token_lengths": lens}
            chunk_path = local / (prefix + ".npz")
            chunk_path.parent.mkdir(parents=True, exist_ok=True)
            save_npz(chunk_path, values)
            sync_file(chunk_path, path)
            atomic_json(
                local / (prefix + ".complete.json"),
                {
                    "binding_sha256": expected,
                    "order_sha256": order,
                    "sha256": digest(path),
                    "rows": len(chunk),
                },
            )
            sync_file(local / (prefix + ".complete.json"), marker)
        if values["token_lengths"].shape != (len(chunk),):
            raise ValueError("Test token index shape mismatch")
        lengths.extend(values["token_lengths"].tolist())
        for h in HEADS:
            k = len(binding["labels"][h])
            if (
                values[h].shape != (len(chunk), k)
                or not np.isfinite(values[h]).all()
                or np.any((values[h] < 0) | (values[h] > 1))
            ):
                raise ValueError("invalid Test chunk probabilities")
            parts[h].append(values[h])
        print(
            {
                "internal_test_predictions_completed": min(offset + width, len(rows)),
                "of": len(rows),
                "metric_scoring_started": False,
            }
        )
    return {
        h: np.concatenate(v) if v else np.zeros((0, len(binding["labels"][h])))
        for h, v in parts.items()
    }, lengths


def load_predictor(selected, s, labels, parents):
    kind = s["source_binding"]["kind"]
    model = Path(selected) / s["training_model_generation"]["model_filename"]
    if kind == "lr":
        import joblib

        from .head_baselines import baseline_probabilities

        bundle = joblib.load(model)
        raw = lambda x: baseline_probabilities(bundle, x)
        logits = False
    elif kind == "mlp":
        import torch

        from .head_mlp import MultiTaskMLP, mlp_logits

        bundle = torch.load(model, map_location="cpu", weights_only=True)
        net = MultiTaskMLP({h: len(labels[h]) for h in HEADS}).float().eval()
        net.load_state_dict(bundle["state_dict"])
        raw = lambda x: mlp_logits(net, x, "cpu")
        logits = True
    else:
        raise ValueError("unsupported selected model kind")
    thresholds = json.loads((Path(selected) / "thresholds.json").read_text())
    if bundle["labels"] != labels or bundle["thresholds"] != thresholds:
        raise ValueError("selected target order/threshold identity mismatch")
    if any(not np.array_equal(bundle["parents"][h], v) for h, v in parents.items()):
        raise ValueError("selected model taxonomy ownership mismatch")
    available = {h: bool(bundle["status"][h]["available"]) for h in HEADS}
    if not all(available.values()):
        raise ValueError("selected primary head unavailable")
    return (
        lambda x: constrain(raw(x), labels, parents, available, logits=logits),
        thresholds,
        available,
    )


def verified_encoder(root, policy, device):
    from .embedding_runtime import (
        MODEL_FILES,
        MODEL_ID,
        REVISION,
        WEIGHTS_SHA256,
        FrozenE5,
    )

    root = Path(root)
    metadata = policy["encoder"]["encoder"]
    if (
        metadata.get("model_id") != MODEL_ID
        or metadata.get("encoder_revision") != REVISION
        or metadata.get("tokenizer_revision") != REVISION
        or set(metadata.get("files", {})) != set(MODEL_FILES)
        or metadata["files"]["model.safetensors"]["sha256"] != WEIGHTS_SHA256
    ):
        raise ValueError(
            "encoder/tokenizer artifact metadata differs from the pinned model"
        )
    for name, info in metadata["files"].items():
        if Path(name).name != name or digest(root / name) != info["sha256"]:
            raise ValueError(
                "encoder/tokenizer artifact differs from frozen Validation encoder"
            )
    for name, expected in policy["source_spec"]["embedding_dependency_pins"].items():
        if importlib.metadata.version(name) != expected:
            raise ValueError("encoder environment mismatch: " + name)
    return FrozenE5(root, device, metadata, max_length=128)


def export_test_report(
    root, data, p, contract, audit, exclusions, all_rows, lengths, binding
):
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
    ci, reps = bootstrap(data, p, contract, 1000, 42)
    metrics["bootstrap"] = ci
    metrics["evaluation_scope"] = "proxy-label internal Test"
    metrics["reviewed_stratum_policy"] = (
        "head-specific evidenced independent human review only"
    )
    metrics["selection_use"] = False
    metrics["validation_selected_winner_preserved"] = True
    metrics["test_evaluated"] = True
    metrics["external_unseen_accessed"] = False
    known_excluded = {
        h: dict(
            Counter(
                r[h + "_reason"] or "not_eval_eligible"
                for r in all_rows
                if not r[h + "_eval_eligible"]
            )
        )
        for h in HEADS
    }
    metrics["count_reconciliation"] = {
        "internal_test_total": len(all_rows) + len(exclusions),
        "source_excluded_rows": len(exclusions),
        "source_exclusion_reasons": audit["exclusion_reasons"],
        "rule_gated_rows": audit["rule_gated_test_rows"],
        "model_prediction_rows": len(data["rows"]),
        "nongated_no_eligible_head_rows": len(all_rows) - len(data["rows"]),
        "per_head_n_eval": {h: metrics["heads"][h]["n_eval"] for h in HEADS},
        "per_head_ineligible_reasons": known_excluded,
        "gate_source_category_disagreements": audit[
            "gate_source_category_disagreements"
        ],
        "gate_source_category_counts": audit["gate_source_category_counts"],
        "rule_gate_model_metrics": "excluded; rule category Unclear audited separately",
    }
    for h in HEADS:
        if metrics["heads"][h]["n_eval"] != sum(
            r[h + "_eval_eligible"] for r in all_rows
        ):
            raise ValueError("Test head eligibility count did not reconcile")
    atomic_json(root / "metrics_test.json", metrics)
    atomic_json(root / "bootstrap.json", ci)
    save_npz(root / "bootstrap_replicates.npz", reps)
    atomic_json(root / "metric_contract.json", binding["policy"]["metric_protocol"])
    from .val_io import csv_file

    plots = []
    for h in HEADS:
        head = metrics["heads"][h]
        fields = [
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
        ]
        csv_file(root / ("per_class_" + h + ".csv"), head["per_label"], fields)
        if h not in ("subject_tags", "editorial_format"):
            # Full CSV only: avoid choosing a display-label subset from Test support.
            counts = head["confusion_counts"]
            norm = head["confusion_row_normalized"]
            columns = [*data["labels"][h], "NO_VALID_PREDICTION"]
            for name, matrix in (("counts", counts), ("row_normalized", norm)):
                if matrix is not None:
                    csv_file(
                        root / f"confusion_{h}_{name}.csv",
                        [
                            {
                                "truth": label,
                                **dict(zip(columns, matrix[i], strict=True)),
                            }
                            for i, label in enumerate(data["labels"][h])
                        ],
                        ["truth", *columns],
                    )
            if h != "subcategory":
                plot = confusion_exports(root, h, head, data["labels"][h])
                if plot:
                    plots.append(plot)
    cells = breakdowns(data, p, contract)
    atomic_json(root / "breakdowns.json", cells)
    csv_file(
        root / "breakdowns.csv",
        [
            {**r, "class_support": json.dumps(r["class_support"], sort_keys=True)}
            for r in cells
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
    by_language = {}
    for r, length in zip(data["rows"], lengths, strict=True):
        by_language.setdefault(r["language_group"] or "unknown", []).append(length)
    atomic_json(
        root / "length_audit_test.json",
        {
            "max_length": 128,
            "encoded": len(lengths),
            "truncated": sum(v > 128 for v in lengths),
            "by_supplied_language": {
                k: {"rows": len(v), "truncated": sum(n > 128 for n in v)}
                for k, v in by_language.items()
            },
        },
    )
    summary = [
        "# Proxy-label internal Test",
        "",
        "Frozen validation-selected model: " + binding["winner"],
        "",
        "Per-head known labels and masks; no confidence-based filtering. Direct/finalized is not human gold. Weak format references remain weak unless independently reviewed.",
        "",
        "| Head | Primary F1 | n_eval | Independently reviewed n_eval |",
        "|---|---:|---:|---:|",
    ]
    for h in HEADS:
        summary.append(
            f"| {h} | {metrics['heads'][h]['metrics']['primary']} | {metrics['heads'][h]['n_eval']} | {metrics['strata']['human_reviewed']['heads'][h]['n_eval']} |"
        )
    summary.extend(
        [
            "",
            "No fitting, threshold adjustment or Test-informed winner change. External unseen data remains untouched.",
            "",
            "## Membership, gate and eligibility audit",
            "",
            json.dumps(metrics["count_reconciliation"], indent=2),
            "",
            "Intervals are conditional on observed label/component coverage; see bootstrap caveats. Review <0.50 is uncalibrated.",
        ]
    )
    (root / "internal_test_summary.md").write_text("\n".join(summary) + "\n")
    body = [
        '<!doctype html><meta charset="utf-8"><title>Internal Test</title><style>body{font:15px system-ui;max-width:1100px;margin:30px auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}img{max-width:100%}</style>',
        "<h1>Proxy-label internal Test</h1><pre>"
        + html.escape("\n".join(summary))
        + "</pre>",
        "<h2>Metrics, provenance and uncertainty</h2><pre>"
        + html.escape(json.dumps(metrics, ensure_ascii=False, indent=2))
        + "</pre>",
        "<h2>Breakdowns</h2><pre>"
        + html.escape(json.dumps(cells, ensure_ascii=False, indent=2))
        + "</pre>",
    ]
    for plot in plots:
        body.append(
            '<img alt="Confusion matrix" src="data:image/png;base64,'
            + base64.b64encode(plot.read_bytes()).decode()
            + '">'
        )
    (root / "report_test.html").write_text("\n".join(body))
    return metrics


def evaluate_test(
    policy_root,
    selected,
    training_package,
    staged,
    encoder_root,
    local_root,
    output_root,
    *,
    execute=False,
    resume=False,
    device="cpu",
):
    require_launch(
        execute
    )  # Before filesystem access or heavy imports; no implicit Test run.
    separate_outputs(
        local_root,
        output_root,
        [policy_root, selected, training_package, staged, encoder_root],
    )
    try:
        return _evaluate(
            policy_root,
            selected,
            training_package,
            staged,
            encoder_root,
            local_root,
            output_root,
            resume,
            device,
        )
    except Exception as exc:
        event(
            output_root,
            "internal_test_failed",
            {
                "exception": type(exc).__name__,
                "message": str(exc)
                if isinstance(exc, ValueError)
                else "final evaluation interrupted; verified chunks preserved; explicit resume required",
            },
        )
        raise


def _evaluate(
    policy_root,
    selected,
    training_package,
    staged,
    encoder_root,
    local_root,
    output_root,
    resume,
    device,
):
    policy, s, rows, exclusions, audit = validate_sources(
        policy_root, selected, training_package, staged
    )
    if device not in ("cpu", "cuda"):
        raise ValueError("explicit CPU or CUDA device required")
    taxonomy = json.loads((Path(selected) / "taxonomy.json").read_text())
    asset = json.loads((Path(training_package) / "preprocessing.json").read_text())
    for r in rows:
        prepared = prepare(r["raw_caption"], r["hashtags"], asset)
        if (
            r["split"] != "test"
            or r["gate_unclear"]
            or r["reason"]
            or prepared["gate_unclear"]
            or prepared["model_text"] != r["model_text"]
            or sha(r["model_text"]) != r["input_hash"]
        ):
            raise ValueError(
                "Test preprocessing, gate or stored input disagreement; no silent exclusion"
            )
    eligible = [r for r in rows if any(r[h + "_eval_eligible"] for h in HEADS)]
    if not eligible:
        raise ValueError("no eligible internal Test rows; no scoring performed")
    data = prepare_test_targets(eligible, taxonomy)
    labels, parents = taxonomy_info(taxonomy)
    binding = {
        "version": "output01_final_test_run_v1",
        "policy_sha256": digest(Path(policy_root) / "manifest.json"),
        "policy": policy,
        "selected_bundle_sha256": digest(Path(selected) / "manifest.json"),
        "winner": policy["winner"],
        "staged_package_sha256": digest(Path(staged) / "manifest.json"),
        "labels": labels,
        "ordered_input_sha256": fingerprint(
            [(r["post_id"], r["input_hash"]) for r in eligible]
        ),
        "device": device,
        "python": platform.python_version(),
        "versions": {
            n: importlib.metadata.version(n)
            for n in policy["source_spec"]["embedding_dependency_pins"]
        },
    }
    ident = "internal_test_" + fingerprint(binding)[:24]
    remote = Path(output_root) / "evaluations" / ident
    local = Path(local_root) / ident
    if (remote / "manifest.json").exists():
        verified(remote)
        if json.loads((remote / "evaluation_job.json").read_text()) != binding:
            raise ValueError("completed Test run contract differs")
        return remote
    local.mkdir(parents=True, exist_ok=True)
    backend = verified_encoder(encoder_root, policy, device)
    predict, thresholds, available = load_predictor(selected, s, labels, parents)
    p, lengths = predict_chunks(
        eligible, policy, binding, backend, predict, local, remote, resume=resume
    )
    extra = {r["post_id"]: r for r in eligible}
    # Shared serializer is split-agnostic; rename its legacy filename immediately.
    # Oracle values are identical placeholders and are never used/reported as diagnostics.
    persist_predictions(
        local,
        data,
        p,
        p,
        thresholds,
        available,
        {"scope": "internal_test", "winner": policy["winner"]},
        extra,
        taxonomy,
    )
    os.replace(local / "predictions_val.parquet", local / "predictions_test.parquet")
    contract = json.loads((local / "contract.json").read_text())
    contract.update(
        version="output01_internal_test_predictions_v1",
        split="test",
        oracle_parent_diagnostics_available=False,
    )
    atomic_json(local / "contract.json", contract)
    saved_rows = pq.read_table(local / "predictions_test.parquet").to_pylist()
    breakdown_fields = (
        "language",
        "original_hashtags_present",
        "word_bucket",
        "needs_review_uncalibrated",
    )
    data["rows"] = [
        {**source_row, **{key: saved_row[key] for key in breakdown_fields}}
        for source_row, saved_row in zip(data["rows"], saved_rows, strict=True)
    ]
    # Preserve original source evidence, source masks and all nongated row statuses privately.
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    k: v
                    for k, v in r.items()
                    if k not in ("raw_caption", "body", "model_text")
                }
                for r in rows
            ]
        ),
        local / "source_metadata_test.parquet",
        compression="zstd",
    )
    atomic_json(
        local / "prediction_index.json",
        [
            {
                "post_id": r["post_id"],
                "input_hash": r["input_hash"],
                "status": "predicted"
                if any(r[h + "_eval_eligible"] for h in HEADS)
                else "no_eligible_head",
            }
            for r in rows
        ]
        + [
            {
                "post_id": r["post_id"],
                "status": "source_excluded",
                "gate": r["gate_unclear"],
                "reason": r["reason"],
            }
            for r in exclusions
        ],
    )
    atomic_json(local / "source_audit.json", audit)
    atomic_json(local / "thresholds.json", thresholds)
    publish(
        Path(selected) / "selection_manifest.json",
        local / "original_selection_manifest.json",
    )
    metrics = export_test_report(
        local, data, p, contract, audit, exclusions, rows, lengths, binding
    )
    atomic_json(
        local / "logs.json",
        {
            "final_evaluation_explicitly_launched": True,
            "fitting": False,
            "threshold_adjustment": False,
            "test_based_selection": False,
            "external_unseen_accessed": False,
            "structural_audit": metrics["structural_audit"],
        },
    )
    # Restore verified prior chunks into a new local session before sealing.
    for path in sorted(remote.rglob("*")):
        if path.is_file():
            target = local / path.relative_to(remote)
            if not target.exists():
                publish(path, target)
    seal(
        local,
        {
            "kind": "proxy_label_internal_test_evaluation",
            "binding_sha256": fingerprint(binding),
            "selection_preserved": True,
        },
    )
    for path in sorted(local.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            sync_file(path, remote / path.relative_to(local))
    sync_file(local / "manifest.json", remote / "manifest.json")
    verified(remote)
    event(
        output_root,
        "internal_test_completed",
        {
            "directory": str(remote),
            "manifest_sha256": digest(remote / "manifest.json"),
            "winner_preserved": policy["winner"],
            "test_used_for_selection": False,
        },
    )
    return remote
