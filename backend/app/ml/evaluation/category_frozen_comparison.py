"""Frozen saved-prediction comparisons. No model loading, inference or data mutation."""

from __future__ import annotations

import json
import math
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.evaluation.category_classification import evaluate
from app.ml.training.category_classification.config import (
    REPO,
    digest,
    file_hash,
    local_path,
    private_directory,
    provenance,
    write_json,
)
from app.ml.training.category_classification.data_contract import verified_captions

SENTINEL = "__excluded_prediction__"
REGISTRY = "experiments/category_classification/registries/frozen_candidates_v1.json"
TAXONOMIES = "experiments/category_classification/taxonomies"
METRIC_TOLERANCE = 1e-9


def read_json(path: Path) -> dict[str, Any]:
    def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)


def scenario_catalog() -> dict[str, Any]:
    """Active and historical definitions share one catalogue; no mapping duplication."""
    catalog = read_json(REPO / TAXONOMIES / "scenario_catalog_v1.json")
    active = catalog["active_scenarios"]
    historical = catalog["historical_scenarios"]
    if len(active + historical) != len(set(active + historical)) or set(active + historical) != set(
        catalog["scenarios"]
    ):
        raise ValueError("Scenario catalogue contains duplicate, missing or conflicting entries")
    for entry in catalog["scenarios"].values():
        if Path(entry["definition"]).name != entry["definition"]:
            raise ValueError("Scenario definitions must be local catalogue filenames")
    return catalog


def scenario_ids(*, active_only: bool = False) -> list[str]:
    catalog = scenario_catalog()
    return (
        catalog["active_scenarios"]
        if active_only
        else catalog["active_scenarios"] + catalog["historical_scenarios"]
    )


def validate_scenario(scenario: dict[str, Any], originals: list[str]) -> None:
    """A total mapping handles each source label once; sentinel is never a target."""
    labels = scenario["evaluation_labels"]
    mapping = scenario["mapping"]
    if set(mapping) != set(originals) or len(mapping) != 23:
        raise ValueError("Scenario must handle all 23 source labels exactly once")
    expected = {"original_23": 23, "reduced_11": 11, "reduced_12": 12}.get(scenario["scenario_id"])
    if len(labels) != expected or len(set(labels)) != expected or SENTINEL in labels:
        raise ValueError("Invalid fixed evaluation label order or sentinel target")
    if set(mapping.values()) - {None} != set(labels):
        raise ValueError("Targets and mapping disagree")
    if {key for key, value in mapping.items() if value is None} != set(
        scenario["excluded_true_categories"]
    ):
        raise ValueError("Exclusion rule must agree with the total mapping")
    if set(scenario["display_names"]) != set(labels):
        raise ValueError("Missing display labels")
    if scenario["scenario_id"] == "original_23" and mapping != {x: x for x in originals}:
        raise ValueError("original_23 must retain every original label")


def align_predictions(
    predictions: pd.DataFrame, development: pd.DataFrame, labels: list[str]
) -> pd.DataFrame:
    """Authoritative left join by stable post ID; never by row order or text."""
    required = {"post_id", "true_category", "predicted_category"}
    if not required <= set(predictions):
        raise ValueError("Missing required prediction fields")
    if predictions.post_id.isna().any() or predictions.post_id.duplicated().any():
        raise ValueError("Duplicate or missing prediction IDs")
    if set(predictions.post_id) != set(development.post_id):
        raise ValueError("Missing or unexpected Development sample IDs")
    if not set(predictions.true_category) <= set(labels) or not set(
        predictions.predicted_category
    ) <= set(labels):
        raise ValueError("Unknown original true or predicted label")
    aligned = development.merge(
        predictions[list(required)], on="post_id", validate="one_to_one", how="left"
    )
    if not aligned.category.equals(aligned.true_category):
        raise ValueError("True labels disagree with frozen Development source")
    if "creator_id" in predictions:
        lookup = predictions.set_index("post_id").creator_id
        if not aligned.creator_id.equals(aligned.post_id.map(lookup)):
            raise ValueError("Creator IDs disagree with frozen Development source")
    return aligned


def apply_scenario(data: pd.DataFrame, scenario: dict[str, Any]) -> pd.DataFrame:
    mapping = scenario["mapping"]
    # Inclusion uses original TRUE labels only. Bad predictions never remove a row.
    result = data.loc[~data.true_category.isin(scenario["excluded_true_categories"])].copy()
    result["original_true_category"] = result.true_category
    result["original_predicted_category"] = result.predicted_category
    result["category"] = result.true_category.map(mapping)
    result["scenario_prediction"] = result.predicted_category.map(mapping).fillna(SENTINEL)
    result["excluded_prediction"] = result.scenario_prediction.eq(SENTINEL)
    result["correct"] = result.category.eq(result.scenario_prediction)
    return result.reset_index(drop=True)


def score(
    data: pd.DataFrame, labels: list[str]
) -> tuple[dict[str, Any], pd.DataFrame, dict[str, Any]]:
    """Reuse fixed-label PRF; replace shared square confusion with a full rectangular one."""
    metrics, categories, _ = evaluate(data, data.scenario_prediction.to_numpy(), labels)
    columns = labels + (
        [SENTINEL] if data.excluded_prediction.any() or len(labels) in {11, 12} else []
    )
    counts = (
        pd.crosstab(data.category, data.scenario_prediction)
        .reindex(index=labels, columns=columns, fill_value=0)
        .fillna(0)
        .astype(int)
    )
    if int(counts.to_numpy().sum()) != len(data):
        raise ValueError("Confusion matrix silently lost retained rows")
    for i, label in enumerate(labels):
        tp = int(((data.category == label) & (data.scenario_prediction == label)).sum())
        categories.loc[i, "false_positives"] = int((data.scenario_prediction == label).sum()) - tp
        categories.loc[i, "false_negatives"] = int((data.category == label).sum()) - tp
    categories[["false_positives", "false_negatives"]] = categories[
        ["false_positives", "false_negatives"]
    ].astype(int)
    categories["low_support"] = categories.support < 30
    totals = counts.sum(axis=1).to_numpy()[:, None]
    normalised = np.divide(
        counts.to_numpy(), totals, out=np.zeros(counts.shape, float), where=totals != 0
    )
    metrics.update(
        correct=int(data.correct.sum()),
        errors=int((~data.correct).sum()),
        excluded_predictions=int(data.excluded_prediction.sum()),
    )
    return (
        metrics,
        categories,
        {
            "true_labels": labels,
            "prediction_columns": columns,
            "counts": counts.to_numpy().tolist(),
            "row_normalised": normalised.tolist(),
            "normalisation": "divide each row by all retained true-category posts, including sentinel predictions; zero-support rows are zero",
        },
    )


def error_flags(rows: pd.Series, ids: list[str]) -> dict[str, bool]:
    """Shared semantics used by tests and mirrored by the offline inspector."""
    correct = [bool(rows[f"{key}__correct"]) for key in ids]
    predictions = [rows[f"{key}__scenario_prediction"] for key in ids]
    return {
        "any_wrong": not all(correct),
        "all_wrong": not any(correct),
        "disagreement": len(set(predictions)) > 1,
        "one_correct_another_wrong": any(correct) and not all(correct),
    }


def population(development: pd.DataFrame, scenario: dict[str, Any]) -> dict[str, Any]:
    keep = ~development.category.isin(scenario["excluded_true_categories"])
    retained = development[keep]
    return {
        "target_categories": len(scenario["evaluation_labels"]),
        "scenario_title": scenario["title"],
        "before_posts": len(development),
        "included_posts": len(retained),
        "excluded_posts": int((~keep).sum()),
        "creators_before": development.creator_id.nunique(),
        "creators_after": retained.creator_id.nunique(),
        "exclusions": development.loc[~keep].category.value_counts().to_dict(),
        "provenance_before": development.data_provenance.fillna("UNKNOWN").value_counts().to_dict(),
        "provenance_after": retained.data_provenance.fillna("UNKNOWN").value_counts().to_dict(),
        "reference_population": scenario["reference_population"],
        "reference_matches": len(retained) == scenario["reference_population"],
        "creator_average_definition": "mean retained-post accuracy per creator, then unweighted average over creators with retained posts",
    }


def validate_register(
    path: Path = REPO / REGISTRY,
) -> tuple[dict[str, Any], pd.DataFrame, dict[str, Any]]:
    register = read_json(path)
    ds = register["dataset"]
    data, metadata, audit = verified_captions(
        local_path(ds["directory"]), ds["raw_dataset_sha256"], ds["raw_split_sha256"]
    )
    if (
        len(data[data.split.eq("Train")]) != ds["expected_train"]
        or len(data[data.split.eq("Development")]) != ds["expected_development"]
    ):
        raise ValueError("Original dataset counts differ")
    ids = [c["candidate_id"] for c in register["candidates"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate registered candidate IDs")
    labels = audit["category_vocabulary"]
    scenarios = {}
    for name in scenario_ids():
        scenario = read_json(REPO / TAXONOMIES / f"{name}_v1.json")
        validate_scenario(scenario, labels)
        scenarios[name] = scenario
    development = data[data.split.eq("Development")].sort_values("post_id").reset_index(drop=True)
    retained_ids = {}
    for name in ["reduced_11", "reduced_12"]:
        retained_ids[name] = development.loc[
            ~development.category.isin(scenarios[name]["excluded_true_categories"]), "post_id"
        ].tolist()
    if retained_ids["reduced_11"] != retained_ids["reduced_12"]:
        raise ValueError("Historical reduced_11 and active reduced_12 retain different sample IDs")
    return (
        register,
        data[data.split.eq("Development")].sort_values("post_id").reset_index(drop=True),
        {
            "dataset_hash": metadata["dataset_hash"],
            "split_hash": metadata["split_hash"],
            "existing_preparation_config_hash": metadata.get("preparation_config_hash"),
            "logical_fingerprints": {k: v for k, v in metadata.items() if "fingerprint" in k},
            "hash_scope": "raw Parquet file bytes, streamed via established dataset validator",
            "labels": labels,
            "scenarios": scenarios,
            "limitations": audit["limitations"],
            "reduced_population_identity": {
                "same_sample_ids": True,
                "retained_posts": len(retained_ids["reduced_12"]),
                "ordered_post_ids_sha256": digest(retained_ids["reduced_12"]),
                "compared_scenarios": ["reduced_11", "reduced_12"],
            },
        },
    )


def checked_candidate(
    candidate: dict[str, Any], context: dict[str, Any], development: pd.DataFrame
) -> tuple[pd.DataFrame | None, dict[str, Any]]:
    status: dict[str, Any] = {
        "candidate_id": candidate["candidate_id"],
        "run_id": candidate["run_id"],
        "role": candidate["role"],
        "method_id": candidate["method_id"],
        "authoritative_designation": candidate["authoritative_designation"],
        "missing": dict(candidate.get("missing_reasons", {})),
        "artifacts": {},
        "trained_class_order": candidate["trained_class_order"],
        "selected_settings": candidate.get("hyperparameters"),
        "components": candidate.get("components"),
        "verification": "unavailable",
        "completion_status": None,
        "configuration": None,
        "environment": None,
        "historical_metrics": None,
        "runtime": None,
        "metric_comparison": None,
    }
    recorded = {}
    if candidate.get("archive"):
        root = local_path(candidate["archive"])
        recorded = {
            str((root / name).resolve()): value
            for value, name in (
                line.split("  ", 1) for line in (root / "CHECKSUMS.sha256").read_text().splitlines()
            )
        }
    for purpose, raw in candidate["paths"].items():
        path = local_path(raw)
        if not path.is_file():
            status["missing"][purpose] = "Referenced artifact unavailable"
            status["artifacts"][purpose] = {
                "path": raw,
                "present": False,
                "bytes": None,
                "sha256": None,
            }
            continue
        size = path.stat().st_size
        expected = recorded.get(str(path))
        frozen_hash = candidate.get("expected_artifact_sha256", {}).get(purpose, {}).get("sha256")
        inherited = purpose in {"model", "encoder_weights"} and (
            expected is not None
            or candidate.get("expected_artifact_sha256", {})
            .get(purpose, {})
            .get("evidence", "")
            .startswith("inherited")
        )
        actual = (expected or frozen_hash) if inherited else file_hash(path)
        if (expected is not None and actual != expected) or (
            frozen_hash is not None and actual != frozen_hash
        ):
            raise ValueError("Corrupt archived artifact: " + raw)
        status["artifacts"][purpose] = {
            "path": raw,
            "present": True,
            "bytes": size,
            "sha256": actual,
            "hash_verification": "inherited archived hash, not recalculated"
            if inherited
            else "streamed and checked against archive"
            if expected
            else "streamed at comparison generation; original preservation checksum unavailable",
        }
    paths = candidate["paths"]
    if paths.get("metrics") and local_path(paths["metrics"]).is_file():
        metrics = read_json(local_path(paths["metrics"]))
        status["historical_metrics"] = metrics.get("selected", metrics.get("overall"))
        status["runtime"] = metrics.get("runtime")
        if status["historical_metrics"] is None and "macro_f1" in metrics:
            status["historical_metrics"] = metrics
    if paths.get("manifest") and local_path(paths["manifest"]).is_file():
        manifest = read_json(local_path(paths["manifest"]))
        if (
            manifest.get("dataset_hash") != context["dataset_hash"]
            or manifest.get("split_hash") != context["split_hash"]
        ):
            status["verification"] = "incompatible"
            status["missing"]["compatibility"] = "Candidate dataset/split mismatch"
            return None, status
        if (
            manifest.get("method_id") != candidate["method_id"]
            or manifest.get("evaluation_split", "Development") != "Development"
        ):
            status["verification"] = "incompatible"
            status["missing"]["compatibility"] = "Candidate task/split identity differs"
            return None, status
        if (
            manifest.get("labels", candidate["trained_class_order"])
            != candidate["trained_class_order"]
        ):
            status["verification"] = "incompatible"
            status["missing"]["compatibility"] = (
                "Trained class ordering conflicts with preservation record"
            )
            return None, status
        if manifest.get("taxonomy_id", "category_taxonomy_v1_23") != "category_taxonomy_v1_23":
            status["verification"] = "incompatible"
            status["missing"]["compatibility"] = "Candidate taxonomy differs"
            return None, status
        status["completion_status"] = manifest.get("status")
        status["training_record"] = {
            k: manifest.get(k)
            for k in ["training_seconds", "selected_checkpoint", "selection", "training_identity"]
            if k in manifest
        }
        status["environment"] = {
            k: manifest.get(k)
            for k in [
                "dependencies",
                "hardware",
                "seed",
                "encoder",
                "code_revision",
                "dirty_working_tree",
            ]
        }
        if manifest.get("status") != "complete":
            status["missing"]["completion"] = "Manifest does not designate a completed candidate"
            return None, status
    if paths.get("config") and local_path(paths["config"]).is_file():
        config = read_json(local_path(paths["config"]))
        status["configuration"] = {
            k: config.get(k)
            for k in [
                "model_type",
                "feature_mode",
                "fixed",
                "encoder",
                "seed",
                "C",
                "class_weight",
                "solver",
                "max_iter",
                "tolerance",
                "learning_rate",
                "epochs",
            ]
            if k in config
        }
    prediction = status["artifacts"].get("predictions", {})
    if not prediction.get("present"):
        return None, status
    frame = pd.read_parquet(local_path(paths["predictions"]))
    status["probability_export_order"] = [
        x.removeprefix("probability__") for x in frame if x.startswith("probability__")
    ]
    try:
        aligned = align_predictions(frame, development, context["labels"])
    except ValueError as error:
        status["verification"] = "incompatible"
        status["missing"]["alignment"] = str(error)
        return None, status
    status["verification"] = (
        "verified_saved_run"
        if candidate["authoritative_designation"] and candidate["trained_class_order"]
        else "partial_export_only_non_authoritative"
    )
    status["supported_scenarios"] = scenario_ids()
    return aligned, status


def build(register_path: Path, names: list[str], output: Path) -> Path:
    register, development, context = validate_register(register_path)
    if not set(names) <= set(context["scenarios"]) or len(names) != len(set(names)):
        raise ValueError("Unknown or duplicate scenario")
    directory = output / (
        datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S") + "_frozen_comparison_" + uuid.uuid4().hex[:8]
    )
    private_directory(directory)
    candidates, frames = [], {}
    for candidate in register["candidates"]:
        frame, status = checked_candidate(candidate, context, development)
        candidates.append(status)
        if frame is not None:
            frames[candidate["candidate_id"]] = frame
    payload: dict[str, Any] = {
        "register": register,
        "validation": candidates,
        "scenarios": {},
        "limitations": context["limitations"],
    }
    overall_all, reconciliation = [], []
    for name in names:
        scenario = context["scenarios"][name]
        folder = directory / name
        folder.mkdir(mode=0o700)
        pop = population(development, scenario)
        if not pop["reference_matches"]:
            raise ValueError("Computed scenario population differs from the declared reference")
        write_json(folder / "population_summary.json", pop)
        keep = ~development.category.isin(scenario["excluded_true_categories"])
        inspector = (
            development.loc[
                keep,
                [
                    "post_id",
                    "creator_id",
                    "group_id",
                    "data_provenance",
                    "original_caption",
                    "category",
                ],
            ]
            .copy()
            .reset_index(drop=True)
        )
        inspector = inspector.rename(columns={"category": "original_true_category"})
        inspector["scenario_true_category"] = inspector.original_true_category.map(
            scenario["mapping"]
        )
        overall, per_categories, provenance_rows, matrices, breakdown = [], [], [], {}, []
        for candidate in candidates:
            key = candidate["candidate_id"]
            if key not in frames:
                overall.append(
                    {
                        "candidate_id": key,
                        "verification": candidate["verification"],
                        "posts": None,
                        "macro_f1": None,
                        "accuracy": None,
                        "weighted_f1": None,
                        "creator_average_accuracy": None,
                        "correct": None,
                        "errors": None,
                        "excluded_predictions": None,
                    }
                )
                continue
            mapped = apply_scenario(frames[key], scenario)
            metrics, per_category, matrix = score(mapped, scenario["evaluation_labels"])
            record = {"candidate_id": key, "verification": candidate["verification"], **metrics}
            overall.append(record)
            per_categories.append(per_category.assign(candidate_id=key))
            matrices[key] = matrix
            for column in [
                "original_predicted_category",
                "scenario_prediction",
                "correct",
                "excluded_prediction",
            ]:
                inspector[f"{key}__{column}"] = mapped[column].to_numpy()
            for original, count in (
                mapped.loc[mapped.excluded_prediction]
                .original_predicted_category.value_counts()
                .items()
            ):
                breakdown.append(
                    {
                        "candidate_id": key,
                        "original_excluded_prediction": original,
                        "posts": int(count),
                    }
                )
            for origin, subset in mapped.groupby(mapped.data_provenance.fillna("UNKNOWN")):
                scores, category_scores, _ = score(subset, scenario["evaluation_labels"])
                supported = category_scores.loc[category_scores.supported, "category"].tolist()
                provenance_rows.append(
                    {
                        "candidate_id": key,
                        "provenance": origin,
                        **scores,
                        "fixed_label_count": len(scenario["evaluation_labels"]),
                        "true_supported_macro_f1": float(
                            category_scores.loc[category_scores.supported, "f1"].mean()
                        ),
                        "true_supported_categories": supported,
                        "predictions_outside_true_supported_labels": int(
                            (~subset.scenario_prediction.isin(supported)).sum()
                        ),
                    }
                )
            if name == "original_23":
                historical = candidate["historical_metrics"] or {}
                differences = {
                    metric: {
                        "historical": historical.get(metric),
                        "recomputed": metrics[metric],
                        "matches": None
                        if historical.get(metric) is None
                        else math.isclose(
                            float(historical[metric]),
                            metrics[metric],
                            abs_tol=METRIC_TOLERANCE,
                            rel_tol=0,
                        ),
                    }
                    for metric in [
                        "accuracy",
                        "macro_f1",
                        "weighted_f1",
                        "creator_average_accuracy",
                    ]
                }
                candidate["metric_comparison"] = differences
                reconciliation.append(
                    {
                        "candidate_id": key,
                        "tolerance_absolute": METRIC_TOLERANCE,
                        "metrics": differences,
                    }
                )
        pd.DataFrame(overall).to_csv(folder / "overall_metrics.csv", index=False)
        per = pd.concat(per_categories, ignore_index=True) if per_categories else pd.DataFrame()
        per.to_csv(folder / "per_category_metrics.csv", index=False)
        pd.DataFrame(provenance_rows).to_csv(folder / "provenance_metrics.csv", index=False)
        inspector.to_csv(folder / "aligned_predictions.csv", index=False)
        pd.DataFrame(
            breakdown, columns=["candidate_id", "original_excluded_prediction", "posts"]
        ).to_csv(folder / "excluded_prediction_breakdown.csv", index=False)
        write_json(folder / "confusion_matrices.json", matrices)
        payload["scenarios"][name] = {
            "definition": scenario,
            "population": pop,
            "overall": overall,
            "per_category": per.to_dict("records"),
            "provenance": provenance_rows,
            "errors": inspector.fillna("").to_dict("records"),
            "matrices": matrices,
            "excluded_predictions": breakdown,
            "participants": list(frames),
        }
        overall_all += [{"scenario_id": name, **r} for r in overall]
    pd.DataFrame(overall_all).to_csv(directory / "scenario_comparison.csv", index=False)
    validation = {
        "verified_utc": datetime.now(UTC).isoformat(),
        "candidates": candidates,
        "metric_reconciliation": reconciliation,
        "reduced_population_identity": context["reduced_population_identity"],
        "population_alignment": "All participating exports joined one-to-one against the same frozen Development IDs/labels",
        "missing_method03": None
        if "method03_designated" in frames
        else "No comparable completed Method03 export; no unweighted experiment assumed complete",
        "visual_inspection": "See handoff: visual inspection is separate from numerical validation",
    }
    write_json(directory / "validation_summary.json", validation)
    manifest = {
        "status": "complete_with_explicit_artifact_gaps",
        "generated_utc": validation["verified_utc"],
        "candidate_register_version": register["register_version"],
        "register_sha256": file_hash(register_path),
        "raw_dataset": context["dataset_hash"],
        "raw_split": context["split_hash"],
        "logical_fingerprints": context["logical_fingerprints"],
        "logical_dataset_fingerprint": None,
        "logical_dataset_fingerprint_reason": "Prepared manifest defines raw-byte dataset/split SHA256; no separately specified logical dataset hash",
        "preparation_config_hash": context.get("existing_preparation_config_hash"),
        "scenario_catalog": {
            "sha256": file_hash(REPO / TAXONOMIES / "scenario_catalog_v1.json"),
            **scenario_catalog(),
        },
        "reduced_population_identity": context["reduced_population_identity"],
        "scenario_definitions": {
            name: {
                "version": context["scenarios"][name]["definition_version"],
                "sha256": file_hash(REPO / TAXONOMIES / f"{name}_v1.json"),
            }
            for name in names
        },
        "source_artifacts": {c["candidate_id"]: c["artifacts"] for c in candidates},
        "included_candidates": list(frames),
        "excluded_candidates": {
            c["candidate_id"]: c["missing"] for c in candidates if c["candidate_id"] not in frames
        },
        "non_authoritative_descriptive_candidates": [
            c["candidate_id"] for c in candidates if not c["authoritative_designation"]
        ],
        "populations": {name: payload["scenarios"][name]["population"] for name in names},
        "metric_definitions": "fixed scenario labels, zero_division=0; sentinel excluded from macro targets but included in accuracy/FNs; creator-average on retained posts only",
        "historical_tolerance": METRIC_TOLERANCE,
        "validation_outcomes": {
            "alignment": validation["population_alignment"],
            "reconciliation": reconciliation,
        },
        "training": False,
        "inference": False,
        "database_access": False,
        "test_access": False,
        **provenance(),
        "comparison_sources_sha256": {
            p.name: file_hash(p) for p in Path(__file__).parent.glob("category_frozen*.py")
        },
    }
    # provenance() describes this reporting process only; no model timing is measured.
    write_json(directory / "comparison_manifest.json", manifest)
    from .category_frozen_html import render

    (directory / "report.html").write_text(render(payload), encoding="utf-8")
    return directory
