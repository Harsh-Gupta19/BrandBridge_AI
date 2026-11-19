"""Same-v1.1-population validation comparison; no fitting, Test or encoder."""

import html
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch

from .annotation_policy import LIMITATIONS, POLICY
from .embedding_cache import atomic_json
from .head_baselines import baseline_probabilities
from .head_data import load_training_data
from .head_hierarchy import constrain, predictions
from .head_metrics import multi_metrics
from .head_mlp import MultiTaskMLP, mlp_logits
from .schema import HEADS
from .val_bootstrap import bootstrap, interval
from .val_io import committed_run, csv_file, fingerprint, seal
from .val_metrics import compute_metrics, head_metrics, pop


def tag_scope_metrics(p, data, thresholds):
    pred = predictions(p, thresholds, data["labels"])["subject_tags"]
    result = {}
    for scope, cols in [
        ("home", data["parents"]["subject_tags"] >= 0),
        ("cross_cutting", data["parents"]["subject_tags"] < 0),
    ]:
        rows = data["eligible"]["subject_tags"]
        mask = data["mask"]["subject_tags"][rows][:, cols]
        if not mask.any():
            result[scope] = {"available": False, "reason": "no_observed_cells"}
        else:
            result[scope] = {
                "available": True,
                "n_eval": int(rows.sum()),
                "label_ids": np.asarray(data["labels"]["subject_tags"])[cols].tolist(),
                **multi_metrics(
                    data["y"]["subject_tags"][rows][:, cols], pred[rows][:, cols], mask
                ),
            }
    return result


def save_validation_predictions(root, p, data, thresholds):
    if data["split"] != "validation":
        raise ValueError("validation only")
    pred = predictions(p, thresholds, data["labels"])
    records = []
    for i, row in enumerate(data["rows"]):
        r = {
            k: row[k]
            for k in ("post_id", "creator_id", "identity_component_id", "input_hash")
        }
        for h in HEADS:
            r[h + "_probabilities"] = p[h][i].tolist()
            r[h + "_prediction"] = pred[h][i].tolist()
            r[h + "_target"] = data["y"][h][i].tolist()
            r[h + "_mask"] = data["mask"][h][i].tolist()
            r[h + "_eligible"] = bool(data["eligible"][h][i])
        records.append(r)
    pq.write_table(
        pa.Table.from_pylist(records),
        Path(root) / "validation_predictions.parquet",
        compression="zstd",
    )


def probabilities_from_run(run, data, device="cpu", *, require_v11):
    meta, files = committed_run(run)
    binding = json.loads(files["run_binding.json"].read_text())
    if require_v11 and binding.get("annotation_policy") != POLICY:
        raise ValueError("new contender has wrong policy")
    if binding["labels"] != data["labels"]:
        raise ValueError("model label order differs")
    if binding["references"]["taxonomy_sha256"] != data["taxonomy_sha256"]:
        raise ValueError("taxonomy source identity mismatch")
    ref = binding["references"]["validation"]
    if (
        ref["input_order_sha256"] != data["reference"]["input_order_sha256"]
        or ref["max_length"] != 128
    ):
        raise ValueError(
            "baseline/new model input population or encoder-length mismatch"
        )
    if ref["cache_id"] != data["reference"]["cache_id"]:
        raise ValueError("models must share the same verified frozen cache")
    # Refuse sklearn pickle drift; notebook pins the same versions as historical runs.
    if binding["kind"] == "lr":
        import sklearn

        if binding["versions"]["scikit-learn"] != sklearn.__version__:
            raise ValueError(
                "historical LR sklearn version differs: use the pinned notebook environment"
            )
        bundle = joblib.load(files["lr_bundle.joblib"])
        raw = baseline_probabilities(bundle, data["x"])
        logits = False
    else:
        bundle = torch.load(
            files["mlp_bundle.pt"], map_location="cpu", weights_only=False
        )
        model = (
            MultiTaskMLP({h: len(data["labels"][h]) for h in HEADS}).to(device).eval()
        )
        model.load_state_dict(bundle["state_dict"])
        raw = mlp_logits(model, data["x"], device)
        logits = True
    if bundle["labels"] != data["labels"]:
        raise ValueError("bundle/binding label mismatch")
    for h in data["parents"]:
        if not np.array_equal(bundle["parents"][h], data["parents"][h]):
            raise ValueError("taxonomy parent mismatch")
    available = {h: s["available"] for h, s in bundle["status"].items()}
    p = constrain(raw, data["labels"], data["parents"], available, logits=logits)
    return (
        p,
        {"available": available, "thresholds": bundle["thresholds"]},
        meta,
        files,
        binding,
    )


def compare(
    package,
    train_cache,
    validation_cache,
    runs,
    output_root,
    *,
    device="cpu",
    resamples=1000,
    freeze=True,
):
    if set(runs) != {"old_lr", "old_mlp", "new_lr", "new_mlp"}:
        raise ValueError("explicit four runs required")
    if resamples != 1000:
        raise ValueError(
            "final comparison requires predeclared 1000 bootstrap resamples"
        )
    _, data, _tax, refs = load_training_data(package, train_cache, validation_cache)
    output_root = Path(output_root).resolve()
    for src in (package, train_cache, validation_cache, *runs.values()):
        if output_root.is_relative_to(Path(src).resolve()) or Path(
            src
        ).resolve().is_relative_to(output_root):
            raise ValueError("comparison output overlaps a source")
    out = output_root / (
        "validation_v11_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    )
    out.mkdir(parents=True, exist_ok=False)
    info = {}
    arrays = {}
    summary = []
    artifacts = {}
    bindings = {}
    support = []
    breakdown = []
    rep_design = None
    for role, path in runs.items():
        p, contract, meta, files, binding = probabilities_from_run(
            path, data, device, require_v11=role.startswith("new_")
        )
        root = out / role
        root.mkdir()
        metrics = compute_metrics(data, p, contract)
        audit = metrics["structural_audit"]
        if any(
            audit[k]
            for k in (
                "subcategory_invalid",
                "tag_invalid",
                "styles_over2",
                "invalid_tag_probability_entries",
                "invalid_subcategory_probability_entries",
                "missing_category_outputs",
                "missing_subcategory_outputs",
                "missing_intent_outputs",
            )
        ):
            raise ValueError("invalid or incomplete hierarchy predictions")
        intervals, rep = bootstrap(data, p, contract, resamples=1000, seed=42)
        if rep_design is not None and intervals["design"] != rep_design:
            raise ValueError("bootstrap groups/draws differ")
        rep_design = intervals["design"]
        arrays[role] = rep
        artifacts[role] = files
        bindings[role] = binding
        atomic_json(root / "metrics_val.json", metrics)
        for h in ("category", "subcategory", "intent"):
            matrix = metrics["heads"][h]["confusion_counts"]
            if matrix is not None:
                csv_file(
                    root / (h + "_confusion.csv"),
                    [
                        {
                            "true_label": data["labels"][h][i],
                            "predicted_label": (
                                [*data["labels"][h], "NO_VALID_PREDICTION"]
                            )[j],
                            "count": int(value),
                        }
                        for i, line in enumerate(matrix)
                        for j, value in enumerate(line)
                    ],
                    ["true_label", "predicted_label", "count"],
                )
        atomic_json(root / "bootstrap.json", intervals)
        atomic_json(
            root / "tag_scope_metrics.json",
            tag_scope_metrics(p, data, contract["thresholds"]),
        )
        np.savez_compressed(root / "bootstrap_replicates.npz", **rep)
        save_validation_predictions(root, p, data, contract["thresholds"])
        for h in HEADS:
            head = metrics["heads"][h]
            for r in head["per_label"]:
                support.append({"run": role, "head": h, **r})
        for axis in (
            "language",
            "platform",
            "record_provenance",
            "original_hashtags_present",
            "word_bucket",
        ):
            for value in sorted({str(r[axis]) for r in data["rows"]}):
                rows = np.array([str(r[axis]) == value for r in data["rows"]])
                for h in HEADS:
                    mask = pop(data, h, "all_eligible_reference") & rows
                    result = head_metrics(
                        data,
                        p,
                        predictions(p, contract["thresholds"], data["labels"]),
                        contract,
                        h,
                        mask,
                    )
                    breakdown.append(
                        {
                            "run": role,
                            "axis": axis,
                            "value": value,
                            "head": h,
                            "n_eval": result["n_eval"],
                            "creators": result["n_creators"],
                            "components": result["n_components"],
                            "primary": result["metrics"]["primary"]
                            if result["n_eval"] >= 30
                            else None,
                            "reason": None if result["n_eval"] >= 30 else "n<30",
                        }
                    )
        info[role] = {
            "run_id": Path(path).name,
            "run_generation_binding_sha256": fingerprint(meta["binding"]),
            "metrics": metrics,
            "intervals": intervals,
            "thresholds_retuned": False,
            "historical_training_policy": binding.get(
                "annotation_policy", "historical_v1"
            ),
            "evaluation_policy": POLICY,
        }
        summary.append(
            {
                "role": role,
                "run_id": Path(path).name,
                "score": metrics["selection_score"],
                **{h: metrics["heads"][h]["metrics"]["primary"] for h in HEADS},
            }
        )
        seal(
            root,
            {
                "annotation_policy": POLICY,
                "role": role,
                "run": str(path),
                "references": refs,
            },
        )
    differences = {}
    for a, b in [("old_lr", "new_lr"), ("old_mlp", "new_mlp"), ("new_lr", "new_mlp")]:
        differences[a + "_vs_" + b] = {}
        for h in (*HEADS, "selection_score"):
            ci = interval(
                arrays[b][h] - arrays[a][h], info[a]["intervals"]["coverage"].get(h)
            )
            ci["caveats"] = sorted(
                set(
                    ci["caveats"]
                    + info[a]["intervals"]["intervals"][h]["caveats"]
                    + info[b]["intervals"]["intervals"][h]["caveats"]
                )
            )
            differences[a + "_vs_" + b][h] = ci
    contenders = [
        r for r in summary if r["role"].startswith("new_") and r["score"] is not None
    ]
    if len(contenders) != 2:
        raise ValueError("both new contenders require every primary output")
    ranked = sorted(contenders, key=lambda r: (-r["score"], r["run_id"]))
    winner = ranked[0]
    report = {
        "annotation_policy": POLICY,
        "reference_limitations": LIMITATIONS,
        "references": refs,
        "summary": summary,
        "runs": info,
        "paired_differences": differences,
        "selected_new_role": winner["role"],
        "selection_rule": "highest eligible post-threshold v1.1 validation score; tie: lexicographic run ID",
        "historical_selection_unchanged": True,
        "test_accessed": False,
        "thresholds_for_comparison": "frozen saved thresholds for each run; no retuning old baselines",
        "bootstrap_coverage_caveat": "paired intervals conditional on observed groups/label coverage; consult per-run bootstrap caveats",
    }
    if freeze:
        chosen = out / "selected_v11_bundle"
        chosen.mkdir()
        role = winner["role"]
        files = artifacts[role]
        for name in (
            "taxonomy.json",
            "run_binding.json",
            "thresholds.json",
            "selection.json",
            "lr_bundle.joblib" if bindings[role]["kind"] == "lr" else "mlp_bundle.pt",
        ):
            shutil.copyfile(files[name], chosen / name)
        atomic_json(
            chosen / "selection_identity.json",
            {
                "annotation_policy": POLICY,
                "role": role,
                "run_id": winner["run_id"],
                "score": winner["score"],
                "all_contenders": summary,
                "validation_only": True,
                "test_evaluated": False,
                "references": refs,
            },
        )
        seal(
            chosen,
            {"selection": winner, "annotation_policy": POLICY, "validation_only": True},
        )
        report["selected_bundle"] = str(chosen)
    ci = differences["new_lr_vs_new_mlp"]["selection_score"]
    report["new_contenders_near_tie"] = (
        ci["lower"] is not None and ci["lower"] <= 0 <= ci["upper"]
    )
    atomic_json(out / "comparison.json", report)
    csv_file(out / "leaderboard.csv", summary, ["role", "run_id", "score", *HEADS])
    csv_file(
        out / "breakdowns.csv",
        breakdown,
        [
            "run",
            "axis",
            "value",
            "head",
            "n_eval",
            "creators",
            "components",
            "primary",
            "reason",
        ],
    )
    # Persist full per-label metric dictionaries without dropping optional fields.
    atomic_json(out / "per_label.json", support)
    if support:
        csv_file(
            out / "per_label.csv",
            support,
            list(dict.fromkeys(k for r in support for k in r)),
        )
    table = (
        "<table><tr><th>Run</th><th>Score</th>"
        + "".join("<th>" + h + "</th>" for h in HEADS)
        + "</tr>"
        + "".join(
            "<tr><td>"
            + html.escape(r["role"])
            + "</td>"
            + "".join(
                "<td>" + ("unavailable" if r[k] is None else f"{r[k]:.4f}") + "</td>"
                for k in ("score", *HEADS)
            )
            + "</tr>"
            for r in summary
        )
        + "</table>"
    )
    text = "Same v1.1 validation rows/masks; frozen saved thresholds; unweighted metrics. Home/cross-cutting tags and grouped uncertainty are saved separately. Historical results remain intact; internal Test was not opened."
    (out / "report.html").write_text(
        '<!doctype html><html><meta charset="utf-8"><title>v1.1 validation comparison</title><body style="font:16px/1.6 system-ui;margin:40px"><h1>Annotation v1.1 validation comparison</h1><p>'
        + text
        + "</p>"
        + table
        + "<p>New selected run: "
        + html.escape(winner["run_id"])
        + "</p><ul>"
        + "".join("<li>" + html.escape(x) + "</li>" for x in LIMITATIONS)
        + "</ul><p>See comparison.json and each bootstrap.json for interval coverage caveats. Near ties are not proof of superiority.</p></body></html>"
    )
    (out / "SUMMARY.md").write_text(
        "# Annotation v1.1 validation comparison\n\n"
        + text
        + "\n\n"
        + json.dumps(summary, indent=2)
        + "\n"
    )
    seal(out, {"annotation_policy": POLICY, "references": refs, "test_accessed": False})
    return out
