"""Sequential, bounded Development selection with durable records of every candidate."""

from __future__ import annotations

import json
import time
import uuid
import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from threadpoolctl import threadpool_limits

from app.ml.evaluation.category_classification import evaluate, write_report
from app.ml.inference.category_classification import prediction_scores
from app.ml.training.category_classification.category_classification_method_01_TF_IDF.model import (
    build_pipeline,
    candidates,
)
from app.ml.training.category_classification.config import (
    METHOD,
    ExperimentConfig,
    file_hash,
    local_path,
    private_directory,
    provenance,
    write_json,
)
from app.ml.training.category_classification.dataset import load_dataset


def _save_candidate(
    directory: Path,
    index: int,
    pipeline: Any,
    dev: pd.DataFrame,
    predicted: Any,
    labels: list[str],
    config: ExperimentConfig,
    metadata: dict[str, Any],
    settings: dict[str, Any],
    scores: dict[str, Any],
    per_category: pd.DataFrame,
    matrix: Any,
    converged: bool,
) -> None:
    """Retain both sides of controlled comparisons without any additional model fit."""
    prefix = directory / f"candidate_{index:03d}"
    prediction_frame = dev[["post_id", "creator_id", "original_caption", "data_provenance"]].copy()
    prediction_frame["true_category"] = dev.category
    prediction_frame["predicted_category"] = predicted
    prediction_frame["correctness"] = (
        prediction_frame.true_category == prediction_frame.predicted_category
    )
    score_type, native_scores = prediction_scores(pipeline, dev.original_caption.tolist())
    score_prefix = "probability" if score_type == "probabilities" else "decision_score"
    for k, category in enumerate(pipeline.classes_):
        prediction_frame[f"{score_prefix}__{category}"] = native_scores[:, k]
    prediction_frame.to_parquet(f"{prefix}_predictions.parquet", index=False)
    per_category.to_csv(f"{prefix}_per_category_metrics.csv", index=False)
    pd.DataFrame(matrix, index=labels, columns=labels).to_csv(
        f"{prefix}_confusion_matrix_counts.csv",
        index_label="true_category",
    )
    joblib.dump(
        {
            "method_id": METHOD,
            "model_type": config.model_type,
            "score_type": score_type,
            "pipeline": pipeline,
            "labels": list(pipeline.classes_),
            "dataset_hash": metadata["dataset_hash"],
            "split_hash": metadata["split_hash"],
            "cleaning": config.cleaning.model_dump(),
        },
        f"{prefix}_pipeline.joblib",
    )
    nutrition = (
        per_category.set_index("category").loc["nutrition"].to_dict()
        if "nutrition" in labels
        else None
    )
    if nutrition is not None:
        nutrition["false_positives"] = int(
            (
                prediction_frame.predicted_category.eq("nutrition")
                & prediction_frame.true_category.ne("nutrition")
            ).sum()
        )
    provenance_metrics = {}
    for origin, subset in dev.groupby("data_provenance"):
        provenance_metrics[origin] = evaluate(
            subset,
            prediction_frame.loc[subset.index, "predicted_category"].to_numpy(),
            labels,
        )[0]
    write_json(
        Path(f"{prefix}_metrics.json"),
        {
            "candidate_id": index,
            "model_type": config.model_type,
            "score_type": score_type,
            "converged": converged,
            "settings": settings,
            "evaluation_split": "Development",
            "overall": scores,
            "nutrition": nutrition,
            "by_record_provenance": provenance_metrics,
        },
    )


def _register(root: Path, record: dict[str, Any]) -> None:
    """Exclusive per-run records avoid unsafe read/modify/write of a shared register."""
    registry = root / "comparison_register"
    registry.mkdir(exist_ok=True)
    with (registry / f"{record['run_id']}.json").open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)


def run_experiment(config: ExperimentConfig, *, tune: bool, command: list[str]) -> Path:
    choices = candidates(config, tune=tune)
    print(
        f"Planned candidates: {len(choices)}; sequential workers=1; threads={config.threads}",
        flush=True,
    )
    dataset_dir = local_path(config.dataset_dir)
    frame, dataset_metadata, audit = load_dataset(dataset_dir)
    if dataset_metadata["preparation_config"]["cleaning"] != config.cleaning.model_dump():
        raise ValueError(
            "Cleaning differs from frozen dataset configuration; create a new data version"
        )
    if not audit["training_allowed"]:
        raise ValueError("Audit blocks training: insufficient Train category coverage")
    data = frame.loc[frame.included]
    train = data[data.split == "Train"]
    dev = data[data.split == "Development"]
    labels = sorted(data.category.unique())
    root = local_path(config.output_root)
    run_id = (
        datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S") + "_" + METHOD + "_" + uuid.uuid4().hex[:8]
    )
    directory = root / run_id
    private_directory(directory)
    write_json(directory / "config.json", config.model_dump())
    metadata = {
        "run_id": run_id,
        "method_id": METHOD,
        "model_type": config.model_type,
        "status": "running",
        "evaluation_split": "Development",
        "refit_train_plus_development": False,
        "dataset_hash": dataset_metadata["dataset_hash"],
        "split_hash": dataset_metadata["split_hash"],
        "dataset_dir": str(dataset_dir),
        "source": dataset_metadata["source"],
        "seed": config.seed,
        "command": command,
        "preprocessing_version": config.cleaning.version,
        "label_map_version": "alphabetical_v1",
        **provenance(),
    }
    write_json(directory / "manifest.json", metadata)
    write_json(directory / "data_audit.json", audit)
    leaderboard: list[dict[str, Any]] = []
    best: tuple[float, int, Any, dict[str, Any], dict[str, Any]] | None = None
    try:
        with threadpool_limits(limits=config.threads):
            for index, settings in enumerate(choices):
                print(
                    f"Candidate {index + 1}/{len(choices)}: {json.dumps(settings, sort_keys=True)}",
                    flush=True,
                )
                record: dict[str, Any] = {
                    "candidate_id": index,
                    "settings": json.dumps(settings, sort_keys=True),
                }
                started = time.perf_counter()
                with warnings.catch_warnings(record=True) as captured:
                    warnings.simplefilter("always")
                    try:
                        pipeline = build_pipeline(config, settings)
                        pipeline.fit(train.original_caption.tolist(), train.category.tolist())
                        record["training_seconds"] = time.perf_counter() - started
                        inference_start = time.perf_counter()
                        predicted = pipeline.predict(dev.original_caption.tolist())
                        record["inference_seconds"] = time.perf_counter() - inference_start
                        scores, candidate_categories, candidate_matrix = evaluate(
                            dev, predicted, labels
                        )
                        converged = not any(
                            issubclass(w.category, ConvergenceWarning) for w in captured
                        )
                        record.update(
                            {
                                "status": "converged" if converged else "unconverged",
                                "macro_f1": scores["macro_f1"],
                                "accuracy": scores["accuracy"],
                                "weighted_f1": scores["weighted_f1"],
                                "creator_average_accuracy": scores["creator_average_accuracy"],
                            }
                        )
                        _save_candidate(
                            directory,
                            index,
                            pipeline,
                            dev,
                            predicted,
                            labels,
                            config,
                            metadata,
                            settings,
                            scores,
                            candidate_categories,
                            candidate_matrix,
                            converged,
                        )
                        if converged and (best is None or scores["macro_f1"] > best[0]):
                            # Explicit-list/grid order is deterministic; the first candidate wins ties.
                            best = (scores["macro_f1"], index, pipeline, settings, record)
                    except Exception as error:
                        record.update(
                            {
                                "status": "failed",
                                "error": f"{type(error).__name__}: {error}",
                                "training_seconds": time.perf_counter() - started,
                            }
                        )
                    record["warnings"] = [f"{w.category.__name__}: {w.message}" for w in captured]
                leaderboard.append(record)
                pd.DataFrame(leaderboard).to_csv(directory / "tuning_results.csv", index=False)
                write_json(directory / "candidate_results.json", leaderboard)
                print(
                    f"  {record['status']}; Development macro-F1={record.get('macro_f1', 'unavailable')}",
                    flush=True,
                )
            if best is None:
                raise ValueError("No converged candidate; inspect tuning_results.csv and warnings")
            _, selected_id, pipeline, settings, selected_record = best
            # Throughput includes cleaning, TF-IDF, prediction and native scores; no loading.
            inference_start = time.perf_counter()
            predicted_all, native_scores = [], []
            for offset in range(0, len(dev), config.batch_size):
                captions = dev.original_caption.iloc[offset : offset + config.batch_size].tolist()
                predicted_all.extend(pipeline.predict(captions))
                score_type, batch_scores = prediction_scores(pipeline, captions)
                native_scores.extend(batch_scores)
            inference_seconds = time.perf_counter() - inference_start
        selected_metrics, per_category, matrix = evaluate(dev, predicted_all, labels)
        majority = (
            train.category.value_counts()
            .rename_axis("category")
            .reset_index(name="n")
            .sort_values(["n", "category"], ascending=[False, True])
            .iloc[0]
            .category
        )
        majority_metrics, _, _ = evaluate(dev, [majority] * len(dev), labels)
        predictions = dev[["post_id", "creator_id", "original_caption"]].copy()
        predictions["true_category"] = dev.category
        predictions["predicted_category"] = predicted_all
        predictions["correctness"] = predictions.true_category == predictions.predicted_category
        for i, category in enumerate(pipeline.classes_):
            prefix = "probability" if score_type == "probabilities" else "decision_score"
            predictions[f"{prefix}__{category}"] = [row[i] for row in native_scores]
        predictions.to_parquet(directory / "predictions.parquet", index=False)
        per_category.to_csv(directory / "per_category_metrics.csv", index=False)
        joblib.dump(
            {
                "method_id": METHOD,
                "model_type": config.model_type,
                "score_type": score_type,
                "pipeline": pipeline,
                "labels": list(pipeline.classes_),
                "dataset_hash": metadata["dataset_hash"],
                "split_hash": metadata["split_hash"],
                "cleaning": config.cleaning.model_dump(),
            },
            directory / "pipeline.joblib",
        )
        loading_start = time.perf_counter()
        joblib.load(directory / "pipeline.joblib")
        loading_seconds = time.perf_counter() - loading_start
        runtime = {
            "training_seconds": selected_record["training_seconds"],
            "artifact_loading_seconds": loading_seconds,
            "search_training_seconds": sum(row["training_seconds"] for row in leaderboard),
            "inference_seconds": inference_seconds,
            "inference_posts_per_second": len(dev) / inference_seconds,
            "batch_size": config.batch_size,
            "threads": config.threads,
            "hardware": metadata["hardware"],
            "warmup": "candidate Development prediction",
            "boundaries": f"training=cleaning+TF-IDF+classifier fit; inference=batched cleaning+features+predict+{score_type}; excludes disk/model loading and report generation",
        }
        metrics = {
            "selected": selected_metrics,
            "model_type": config.model_type,
            "score_type": score_type,
            "majority_baseline": majority_metrics,
            "majority_category": majority,
            "runtime": runtime,
            "selected_candidate_id": selected_id,
            "selection": "Development macro-F1; first candidate wins exact ties; converged only",
        }
        write_json(directory / "metrics.json", metrics)
        write_report(
            directory,
            metrics,
            per_category,
            matrix,
            predictions,
            pd.DataFrame(leaderboard),
            audit,
            settings,
            audit["limitations"],
            config.error_examples,
            model_type=config.model_type,
            score_type=score_type,
        )
        (directory / "summary.md").write_text(
            f"# {METHOD}\n\nModel: {config.model_type}; native output: {score_type}.\n\nDevelopment results only; Train-only selected pipeline.\n\n"
            f"Macro-F1: {selected_metrics['macro_f1']:.6f}; accuracy: {selected_metrics['accuracy']:.6f}; "
            f"majority macro-F1: {majority_metrics['macro_f1']:.6f}.\n\n"
            f"Selected candidate {selected_id}; settings: {json.dumps(settings)}\n\n"
            f"Splits: {json.dumps(audit['splits'])}\n\n"
            + "\n".join(f"- {item}" for item in audit["limitations"])
            + "\n\nSee tuning_results.csv for failures and convergence warnings.\n",
            encoding="utf-8",
        )
        metadata.update(
            {
                "status": "complete",
                "score_type": score_type,
                "selected_candidate_id": selected_id,
                "labels": labels,
                "tuning_budget": len(choices),
                "candidate_statuses": [row["status"] for row in leaderboard],
                "artifacts": {
                    p.name: file_hash(p) for p in directory.iterdir() if p.name != "manifest.json"
                },
            }
        )
        write_json(directory / "manifest.json", metadata)
        _register(
            root,
            {
                "run_id": run_id,
                "method_id": METHOD,
                "model_type": config.model_type,
                "evaluation_split": "Development",
                "dataset_hash": metadata["dataset_hash"],
                "split_hash": metadata["split_hash"],
                "metrics": selected_metrics,
                "timings": runtime,
                "artifact_location": str(directory),
            },
        )
    except Exception as error:
        metadata.update({"status": "failed", "failure": f"{type(error).__name__}: {error}"})
        write_json(directory / "manifest.json", metadata)
        raise
    print(f"Report: {directory / 'report.html'}", flush=True)
    return directory
