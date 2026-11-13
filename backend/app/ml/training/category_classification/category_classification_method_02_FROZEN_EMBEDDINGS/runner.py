"""Train-only linear probing on immutable frozen vectors and fixed Development selection."""

from __future__ import annotations

import html
import importlib.metadata
import json
import sys
import time
import uuid
import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import ParameterGrid
from threadpoolctl import threadpool_limits

from app.ml.evaluation.category_classification import evaluate, write_report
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

from .cache import load_vectors, representative_indices
from .config import METHOD, FrozenConfig
from .inference import save_bundle


def candidate_settings(config: FrozenConfig, tune: bool) -> list[dict[str, Any]]:
    grid = ParameterGrid(config.search if tune else {})
    if len(grid) > config.max_candidates:
        raise ValueError("Classifier search exceeds the declared six-candidate maximum")
    settings = [{"C": config.C, "class_weight": config.class_weight, **value} for value in grid]
    if any(
        value["C"] <= 0 or value["class_weight"] not in [None, "balanced"] for value in settings
    ):
        raise ValueError("Invalid C/class_weight search candidate")
    return settings


def grouped_metrics(
    data: pd.DataFrame, predicted: np.ndarray, labels: list[str], group: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    aggregate = []
    categories = []
    for value, subset in data.groupby(group, dropna=False):
        scores, per_category, _ = evaluate(
            subset, predicted[data.index.get_indexer(subset.index)], labels
        )
        aggregate.append({"group_field": group, "group": str(value), **scores})
        categories.append(per_category.assign(group_field=group, group=str(value)))
    return pd.DataFrame(aggregate), pd.concat(categories, ignore_index=True)


def nutrition_metrics(
    data: pd.DataFrame, predicted: np.ndarray, per_category: pd.DataFrame
) -> dict[str, Any]:
    values = per_category.set_index("category").loc["nutrition"].to_dict()
    truth = data.category.eq("nutrition").to_numpy()
    guesses = predicted == "nutrition"
    values.update(
        false_positives=int((~truth & guesses).sum()), false_negatives=int((truth & ~guesses).sum())
    )
    return values


def training_identity(config: FrozenConfig, cache: dict[str, Any], settings: dict[str, Any]) -> str:
    sources = {str(p.relative_to(REPO)): file_hash(p) for p in Path(__file__).parent.glob("*.py")}
    return digest(
        {
            "cache_key": cache["cache_key"],
            "settings": settings,
            "solver": config.solver,
            "effective_penalty": "l2",
            "max_iter": config.max_iter,
            "tolerance": config.tolerance,
            "seed": config.seed,
            "threads": config.threads,
            "sklearn": importlib.metadata.version("scikit-learn"),
            "fit_libraries": {
                name: importlib.metadata.version(name)
                for name in ["scipy", "threadpoolctl", "joblib"]
            },
            "python": sys.version,
            "sources": sources,
            "code": provenance()["code_revision"],
            "dirty": provenance()["dirty_working_tree"],
        }
    )


def reusable_baseline(root: Path, identity: str) -> tuple[Any, str] | None:
    for path in sorted(root.glob(f"*_{METHOD}_*/manifest.json"), reverse=True):
        manifest = json.loads(path.read_text())
        if (
            manifest.get("run_type") == "baseline"
            and manifest.get("status") == "complete"
            and manifest.get("selected_training_identity") == identity
        ):
            if (
                file_hash(path.parent / "classifier.joblib")
                != manifest["artifacts"]["classifier.joblib"]
            ):
                raise ValueError("Baseline artifact changed; never silently reuse")
            return joblib.load(path.parent / "classifier.joblib"), str(path.parent)
    return None


def run(
    config: FrozenConfig, cache_dir: Path, encoder: Any, tune: bool, command: list[str]
) -> Path:
    choices = candidate_settings(config, tune)
    print(
        f"Planned classifier candidates: {len(choices)}; fixed Development split; threads={config.threads}",
        flush=True,
    )
    data, metadata, audit = verified_captions(
        local_path(config.dataset_dir), config.expected_dataset_hash, config.expected_split_hash
    )
    vectors, mapping, cache = load_vectors(cache_dir, data.post_id.tolist())
    if (
        cache["identity"]["encoder"] != encoder.identity
        or cache["identity"]["dataset_context"]["dataset_hash"] != metadata["dataset_hash"]
        or cache["identity"]["dataset_context"]["split_hash"] != metadata["split_hash"]
    ):
        raise ValueError("Embedding provenance differs from this encoder/data")
    data = data.reset_index(drop=True)
    if not data.post_id.equals(mapping.post_id) or not data.split.equals(mapping.split):
        raise ValueError("Explicit post-ID/split alignment failed")
    data["token_count"] = mapping.token_count
    data["truncated"] = mapping.truncated
    train_mask = data.split.eq("Train").to_numpy()
    dev_mask = data.split.eq("Development").to_numpy()
    train = data[train_mask]
    dev = data[dev_mask]
    labels = list(audit["category_vocabulary"])
    root = local_path(config.output_root)
    directory = root / (
        datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S") + "_" + METHOD + "_" + uuid.uuid4().hex[:8]
    )
    private_directory(directory)
    write_json(directory / "config.json", config.model_dump())
    run_manifest = {
        "method_id": METHOD,
        "run_id": directory.name,
        "run_type": "tune" if tune else "baseline",
        "status": "running",
        "evaluation_split": "Development",
        "dataset_hash": metadata["dataset_hash"],
        "split_hash": metadata["split_hash"],
        "taxonomy_id": "category_taxonomy_v1_23",
        "cache_key": cache["cache_key"],
        "cache_dir": str(cache_dir),
        "encoder": encoder.identity,
        "seed": config.seed,
        "command": command,
        "refit_train_plus_development": False,
        "limits": audit["limitations"],
        **provenance(),
    }
    write_json(directory / "manifest.json", run_manifest)
    write_json(
        directory / "embedding_cache_reference.json",
        {
            "path": str(cache_dir),
            "cache_key": cache["cache_key"],
            "manifest_sha256": file_hash(cache_dir / "manifest.json"),
        },
    )
    write_json(directory / "data_audit.json", audit)
    trials = []
    best = None
    actual_fits = 0
    try:
        with threadpool_limits(limits=config.threads):
            for index, settings in enumerate(choices):
                identity = training_identity(config, cache, settings)
                reused = reusable_baseline(root, identity) if tune else None
                record = {
                    "candidate_id": index,
                    **settings,
                    "training_identity": identity,
                    "reused_baseline": reused[1] if reused else None,
                }
                print(
                    f"Candidate {index + 1}/{len(choices)} {settings}"
                    + (" (verified baseline reuse)" if reused else ""),
                    flush=True,
                )
                started = time.perf_counter()
                with warnings.catch_warnings(record=True) as captured:
                    warnings.simplefilter("always")
                    try:
                        classifier = (
                            reused[0]
                            if reused
                            else LogisticRegression(
                                C=settings["C"],
                                class_weight=settings["class_weight"],
                                solver=config.solver,
                                max_iter=config.max_iter,
                                tol=config.tolerance,
                                random_state=config.seed,
                            )
                        )
                        if not reused:
                            actual_fits += 1
                            classifier.fit(vectors[train_mask], train.category.to_numpy())
                        record["classifier_fit_seconds"] = (
                            0.0 if reused else time.perf_counter() - started
                        )
                        record["reuse_load_seconds"] = (
                            time.perf_counter() - started if reused else 0.0
                        )
                        record["original_classifier_fit_seconds"] = (
                            json.loads((Path(reused[1]) / "metrics.json").read_text())["runtime"][
                                "classifier_fit_seconds"
                            ]
                            if reused
                            else record["classifier_fit_seconds"]
                        )
                        if list(classifier.classes_) != labels:
                            raise ValueError(
                                "Fitted classifier category ordering differs from original taxonomy"
                            )
                        t = time.perf_counter()
                        development_vectors = vectors[dev_mask]
                        batches = [
                            development_vectors[start : start + config.classifier_batch_size]
                            for start in range(0, len(dev), config.classifier_batch_size)
                        ]
                        predicted = np.concatenate([classifier.predict(batch) for batch in batches])
                        proba = np.concatenate(
                            [classifier.predict_proba(batch) for batch in batches]
                        )
                        record["cached_prediction_seconds"] = time.perf_counter() - t
                        scores, per_category, matrix = evaluate(dev, predicted, labels)
                        converged = not any(
                            issubclass(w.category, ConvergenceWarning) for w in captured
                        )
                        record.update(
                            status="converged" if converged else "unconverged",
                            macro_f1=scores["macro_f1"],
                            accuracy=scores["accuracy"],
                            weighted_f1=scores["weighted_f1"],
                        )
                        provenance_scores, provenance_categories = grouped_metrics(
                            dev, predicted, labels, "data_provenance"
                        )
                        truncated_scores, truncated_categories = grouped_metrics(
                            dev, predicted, labels, "truncated"
                        )
                        nutrition = nutrition_metrics(dev, predicted, per_category)
                        predictions = dev[
                            [
                                "post_id",
                                "creator_id",
                                "split",
                                "original_caption",
                                "processed_caption",
                                "data_provenance",
                                "label_provenance",
                                "token_count",
                                "truncated",
                            ]
                        ].copy()
                        predictions["true_category"] = dev.category
                        predictions["predicted_category"] = predicted
                        predictions["correctness"] = (
                            predictions.true_category == predictions.predicted_category
                        )
                        for i, label in enumerate(labels):
                            predictions[f"probability__{label}"] = proba[:, i]
                        prefix = directory / f"candidate_{index:03d}"
                        predictions.to_parquet(f"{prefix}_predictions.parquet", index=False)
                        per_category.to_csv(f"{prefix}_per_category_metrics.csv", index=False)
                        provenance_scores.to_csv(f"{prefix}_provenance_metrics.csv", index=False)
                        write_json(
                            Path(f"{prefix}_metrics.json"),
                            {
                                "overall": scores,
                                "nutrition": nutrition,
                                "provenance": provenance_scores.to_dict("records"),
                                "converged": converged,
                            },
                        )
                        joblib.dump(classifier, f"{prefix}_classifier.joblib")
                        if converged and (best is None or scores["macro_f1"] > best[0]):
                            best = (
                                scores["macro_f1"],
                                index,
                                classifier,
                                settings,
                                scores,
                                per_category,
                                matrix,
                                predictions,
                                provenance_scores,
                                provenance_categories,
                                truncated_scores,
                                truncated_categories,
                                identity,
                            )
                    except Exception as error:
                        record.update(status="failed", error=f"{type(error).__name__}: {error}")
                    record["warnings"] = [f"{w.category.__name__}: {w.message}" for w in captured]
                trials.append(record)
                for message in record["warnings"]:
                    print(f"Candidate {index} warning: {message}", file=sys.stderr, flush=True)
                pd.DataFrame(trials).to_csv(directory / "tuning_results.csv", index=False)
                write_json(directory / "candidate_results.json", trials)
                print(
                    f"  {record['status']} Development macro-F1={record.get('macro_f1', 'unavailable')}",
                    flush=True,
                )
        if best is None:
            raise ValueError("No converged classifier; inspect candidate failures/warnings")
        (
            _,
            selected_id,
            classifier,
            settings,
            scores,
            per_category,
            matrix,
            predictions,
            provenance_scores,
            provenance_categories,
            truncated_scores,
            truncated_categories,
            identity,
        ) = best
        predictions.to_parquet(directory / "predictions.parquet", index=False)
        per_category.to_csv(directory / "per_category_metrics.csv", index=False)
        provenance_scores.to_csv(directory / "provenance_metrics.csv", index=False)
        provenance_categories.to_csv(directory / "provenance_per_category_metrics.csv", index=False)
        truncated_scores.to_csv(directory / "truncation_metrics.csv", index=False)
        truncated_categories.to_csv(directory / "truncation_per_category_metrics.csv", index=False)
        save_bundle(
            directory,
            classifier,
            encoder.identity,
            config.encoder,
            metadata["dataset_hash"],
            metadata["split_hash"],
        )
        majority = (
            train.category.value_counts()
            .rename_axis("category")
            .reset_index(name="n")
            .sort_values(["n", "category"], ascending=[False, True])
            .iloc[0]
            .category
        )
        majority_scores, _, _ = evaluate(dev, np.full(len(dev), majority), labels)
        benchmark = benchmark_inference(config, encoder, classifier, data, mapping)
        runtime = {
            "encoder_weights_bytes": sum(
                p.stat().st_size for p in Path(encoder.snapshot).rglob("*.safetensors")
            )
            if hasattr(encoder, "snapshot")
            else None,
            "memory_after_inference": encoder.memory(),
            "encoder_loading_seconds": getattr(encoder, "loading_seconds", None),
            "embedding_generation_seconds": cache["embedding_seconds"],
            "embedding_generation_boundary": "sum of successful chunk encode calls, including tokenization/forward/pooling/normalization; excludes loading, token audit and cache I/O",
            "cached_prediction_batch_size": config.classifier_batch_size,
            "classifier_fit_seconds": trials[selected_id]["classifier_fit_seconds"],
            "original_classifier_fit_seconds": trials[selected_id][
                "original_classifier_fit_seconds"
            ],
            "search_fit_seconds": sum(r.get("classifier_fit_seconds", 0) for r in trials),
            "cached_vector_prediction_seconds": trials[selected_id]["cached_prediction_seconds"],
            "raw_caption_benchmark": benchmark,
            "embedding_generation_cost_usd": 0,
            "cost_note": "local hardware; excludes electricity and sunk hardware costs",
            "boundaries": "cached prediction includes predict+predict_proba only; raw benchmark includes shared cleaning, tokenization, frozen encoding, normalization, classifier prediction/probabilities",
        }
        metrics = {
            "selected": scores,
            "majority_baseline": majority_scores,
            "majority_category": majority,
            "runtime": runtime,
            "nutrition": nutrition_metrics(
                dev, predictions.predicted_category.to_numpy(), per_category
            ),
            "encoder_revision": config.encoder.revision,
        }
        write_json(directory / "metrics.json", metrics)
        write_report(
            directory,
            metrics,
            per_category,
            matrix,
            predictions,
            pd.DataFrame(trials),
            audit,
            settings,
            audit["limitations"],
            30,
            model_type="frozen_e5_logistic_regression",
            score_type="probabilities",
        )
        page = (directory / "report.html").read_text()
        synthetic = int(dev.data_provenance.eq("SYNTHETIC").sum())
        overlap = set(train.template_hash) & set(dev.template_hash)
        template_posts = int(dev.template_hash.isin(overlap).sum())
        interpretation = f"Development: {synthetic}/{len(dev)} synthetic captions ({synthetic / len(dev):.2%}). Label provenance is unknown. {len(overlap)} heuristic template signatures span Train/Development and affect {template_posts} Development captions ({template_posts / len(dev):.2%}); this is not semantic deduplication. Rare category supports, sequential Development tuning and no reviewed language labels limit generalisation claims. No protected Test data was used by this method. Probabilities are uncalibrated; all 23 categories remain in macro-F1 with zero-division scores set to zero."
        additions = (
            "<h2>Evaluation limitations</h2><p>"
            + html.escape(interpretation)
            + "</p><h2>Frozen encoder identity</h2><pre>"
            + html.escape(json.dumps(encoder.identity, indent=2))
            + "</pre><h2>Record provenance</h2>"
            + provenance_scores.to_html(index=False, escape=True)
            + "<h2>Truncated versus non-truncated</h2>"
            + truncated_scores.to_html(index=False, escape=True)
        )
        (directory / "report.html").write_text(page.replace("</html>", additions + "</html>"))
        comparison = compare_method01(config, metadata, metrics, directory)
        (directory / "summary.md").write_text(
            f"# {METHOD}\n\nDevelopment only. Encoder {config.encoder.model_id}@{config.encoder.revision}.\n\nSelected settings: {settings}. Macro-F1 {scores['macro_f1']:.6f}; accuracy {scores['accuracy']:.6f}.\n\nEmbedding cache {cache['cache_key']}. Real classifier fits this run: {actual_fits}.\n\n"
            + comparison
            + "\n\nLimitations: "
            + "; ".join(audit["limitations"])
            + "\n"
        )
        run_manifest.update(
            status="complete",
            selected_candidate_id=selected_id,
            selected_training_identity=identity,
            actual_classifier_fits=actual_fits,
            labels=labels,
            artifacts={
                p.name: file_hash(p) for p in directory.iterdir() if p.name != "manifest.json"
            },
        )
        write_json(directory / "manifest.json", run_manifest)
        register = local_path(config.output_root) / "comparison_register"
        register.mkdir(exist_ok=True)
        with (register / f"{directory.name}.json").open("x") as stream:
            json.dump(
                {
                    "run_id": directory.name,
                    "method_id": METHOD,
                    "encoder_revision": config.encoder.revision,
                    "dataset_hash": metadata["dataset_hash"],
                    "split_hash": metadata["split_hash"],
                    "evaluation_split": "Development",
                    "metrics": scores,
                    "artifact_location": str(directory),
                },
                stream,
                indent=2,
            )
    except Exception as error:
        run_manifest.update(status="failed", failure=f"{type(error).__name__}: {error}")
        write_json(directory / "manifest.json", run_manifest)
        raise
    print(f"Report: {directory / 'report.html'}", flush=True)
    return directory


def benchmark_inference(
    config: FrozenConfig, encoder: Any, classifier: Any, data: pd.DataFrame, mapping: pd.DataFrame
) -> dict[str, Any]:
    from .encoder import encoder_input

    development = data[data.split.eq("Development")].copy()
    local_mapping = mapping[mapping.split.eq("Development")].copy().reset_index(drop=True)
    local_mapping["row_index"] = np.arange(len(local_mapping))
    indices = representative_indices(development, local_mapping, config.inference_benchmark_size)
    captions = development.reset_index(drop=True).iloc[indices].original_caption.tolist()
    encoder.encode([encoder_input(captions[0])])
    started = time.perf_counter()
    with threadpool_limits(limits=config.threads):
        values = encoder.encode([encoder_input(value) for value in captions])
        classifier.predict(values)
        classifier.predict_proba(values)
    elapsed = time.perf_counter() - started
    return {
        "captions": len(captions),
        "seconds": elapsed,
        "captions_per_second": len(captions) / elapsed,
        "batch_size": config.encoder.batch_size,
        "actual_device": encoder.identity["actual_device"],
        "warmup": "one raw caption before timing",
        "post_id_fingerprint": digest(
            development.reset_index(drop=True).iloc[indices].post_id.tolist()
        ),
        "sample": "deterministic length/provenance/script/emoji coverage; not a representative language-labelled evaluation",
        "encoder_already_loaded": True,
    }


def compare_method01(
    config: FrozenConfig, metadata: dict[str, Any], metrics: dict[str, Any], directory: Path
) -> str:
    archive = local_path(config.method01_archive)
    manifest = json.loads((archive / "archive_manifest.json").read_text())
    if (
        manifest["fingerprints"]["dataset_sha256"] != metadata["dataset_hash"]
        or manifest["fingerprints"]["split_sha256"] != metadata["split_hash"]
    ):
        raise ValueError("Method 01 archive has a different dataset/split")
    if manifest["taxonomy"]["labels"] != metrics["selected"]["category_order"]:
        raise ValueError("Cross-method taxonomy/category ordering differs")
    table = pd.read_csv(archive / "comparison.csv")
    checksums = {}
    if (archive / "CHECKSUMS.sha256").exists():
        for line in (archive / "CHECKSUMS.sha256").read_text().splitlines():
            checksum, name = line.split(maxsplit=1)
            checksums[name.strip().lstrip("*")] = checksum

    def checked_json(relative):
        path = archive / relative
        if relative not in checksums or file_hash(path) != checksums[relative]:
            raise ValueError(f"Archived comparison evidence checksum mismatch: {relative}")
        return json.loads(path.read_text())

    for key, model in manifest.get("models", {}).items():
        if file_hash(archive / "comparison.csv") != checksums.get("comparison.csv"):
            raise ValueError("Archived comparison table checksum mismatch")
        evidence = checked_json(model["comparison_runtime_evidence_path"])
        if (
            evidence["dataset_hash"] != metadata["dataset_hash"]
            or evidence["split_hash"] != metadata["split_hash"]
        ):
            raise ValueError("Archived runtime comparison dataset/split mismatch")
        name = {"logistic_regression": "Logistic Regression", "linear_svm": "Linear SVM"}[key]
        recorded = next(row for row in evidence["comparison"] if row["model"] == name)
        mask = table.candidate.eq(key)
        if not (table.loc[mask, "run_id"] == model["source_run_id"]).all():
            raise ValueError("Archived comparison source run differs")
        for field in ["macro_f1", "accuracy", "weighted_f1"]:
            if not np.allclose(table.loc[mask, field], recorded[field]):
                raise ValueError("Archived metric evidence differs")
        table.loc[mask, "creator_average_accuracy"] = recorded["creator_average_accuracy"]
        table.loc[mask, "classifier_fit_seconds"] = recorded["training_seconds"]
        table.loc[mask, "raw_inference_seconds"] = recorded["predict_plus_native_scores_seconds"]
        table.loc[mask, "raw_inference_captions"] = 6986
        table.loc[mask, "raw_inference_scope"] = (
            "archived full Development; CPU, threads=1, batch=128; loaded pipeline; cleaning/features/predict+native scores"
        )
        table.loc[mask, "pipeline_artifact_bytes"] = recorded["pipeline_bytes"]
        table.loc[mask, "embedding_generation_seconds"] = 0.0
    table["method"] = "Method01 TF-IDF"
    table["encoder_revision"] = "not applicable"
    current = {
        "candidate": "frozen_e5_logistic_regression",
        "method": "Method02 frozen E5",
        "encoder_revision": config.encoder.revision,
        **{
            k: metrics["selected"][k]
            for k in ["macro_f1", "accuracy", "weighted_f1", "creator_average_accuracy"]
        },
        "nutrition_f1": metrics["nutrition"]["f1"],
        "nutrition_precision": metrics["nutrition"]["precision"],
        "nutrition_recall": metrics["nutrition"]["recall"],
        "nutrition_false_positives": metrics["nutrition"]["false_positives"],
        "nutrition_false_negatives": metrics["nutrition"]["false_negatives"],
        "raw_inference_captions_per_second": metrics["runtime"]["raw_caption_benchmark"][
            "captions_per_second"
        ],
        "raw_inference_seconds": metrics["runtime"]["raw_caption_benchmark"]["seconds"],
        "raw_inference_captions": metrics["runtime"]["raw_caption_benchmark"]["captions"],
        "raw_inference_scope": "24-ish coverage captions; loaded encoder; not comparable to archived full-Development CPU benchmark without scope/device adjustment",
        "embedding_generation_seconds": metrics["runtime"]["embedding_generation_seconds"],
        "classifier_fit_seconds": metrics["runtime"]["classifier_fit_seconds"],
        "classifier_artifact_bytes": (directory / "classifier.joblib").stat().st_size,
        "encoder_weights_bytes": metrics["runtime"]["encoder_weights_bytes"],
        "bundle_note": "classifier size excludes the required ~1.1GB pinned encoder; bundle references exact model revision",
    }
    provenance = pd.read_csv(directory / "provenance_metrics.csv")
    for key, column in [
        ("PUBLIC_OBSERVABLE", "public_observable_accuracy"),
        ("SYNTHETIC", "synthetic_accuracy"),
    ]:
        current[column] = float(provenance.loc[provenance.group.eq(key), "accuracy"].iloc[0])
    table = pd.concat([table, pd.DataFrame([current])], ignore_index=True)
    table.to_csv(directory / "method_comparison.csv", index=False)
    html_table = table.to_html(index=False, escape=True)
    (directory / "comparison.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>Method01 versus Method02 — Development</title><h1>Development comparison</h1>'
        + html_table
        + "<p>Same dataset/split/taxonomy; Method01 was not rerun. Runtime scopes/devices differ. Unknown label quality, template overlap and sequential Development selection remain.</p>"
    )
    return "See method_comparison.csv and comparison.html for verified archived Method01 references; no Method01 model was rerun."
