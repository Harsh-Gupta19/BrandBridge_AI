"""Frozen adapted caches, controlled linear probes, bundles and shared reports."""

import json
import time
import warnings
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from app.ml.evaluation.category_classification import evaluate, write_report
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cache import (
    encode_cache,
    load_vectors,
    prepare_mapping,
)
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.inference import (
    predict_captions,
)
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.runner import (
    candidate_settings,
    nutrition_metrics,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.checkpoint import (
    atomic_json,
    checked_manifest,
)
from app.ml.training.category_classification.config import file_hash, local_path, provenance

from .config import METHOD, MetricConfig
from .encoder import AdaptedEncoder


def final_checkpoint(run: Path, config: MetricConfig) -> Path:
    record = json.loads((run / "manifest.json").read_text())
    if record["method_id"] != METHOD or record["status"] != "complete" or record["smoke"]:
        raise ValueError("A complete real Method 04 metric-training run is required")
    for key, value in [
        ("dataset_hash", config.expected_dataset_hash),
        ("split_hash", config.expected_split_hash),
    ]:
        if record[key] != value:
            raise ValueError("Adapted encoder data/split differs")
    selected = json.loads((run / "final_encoder.json").read_text())
    checkpoint = (run / selected["checkpoint"]).resolve()
    if (
        not checkpoint.is_relative_to(run.resolve())
        or file_hash(checkpoint / "checkpoint_manifest.json") != selected["manifest_sha256"]
    ):
        raise ValueError("Final encoder path/checksum differs")
    checked_manifest(checkpoint, record["identity"])
    return checkpoint


def encode(config: MetricConfig, data: pd.DataFrame, run: Path) -> Path:
    checkpoint = final_checkpoint(run, config)
    encoder = AdaptedEncoder(config, checkpoint)
    mapping, inputs = prepare_mapping(data, encoder)
    return encode_cache(
        local_path(config.cache_root),
        mapping,
        inputs,
        encoder,
        {
            "method_id": METHOD,
            "dataset_hash": config.expected_dataset_hash,
            "split_hash": config.expected_split_hash,
            "taxonomy_id": "category_taxonomy_v1_23",
            "adapted_weights_sha256": file_hash(checkpoint / "model.safetensors"),
            "starting_revision": config.encoder.revision,
            "cleaning": "nfc_whitespace_urls_mentions_v1; case preserved",
        },
    )


def save_bundle(directory: Path, classifier: Any, config: MetricConfig, checkpoint: Path) -> None:
    joblib.dump(classifier, directory / "classifier.joblib")
    atomic_json(directory / "label_map.json", list(classifier.classes_))
    checkpoint_record = checked_manifest(checkpoint)
    atomic_json(
        directory / "inference_bundle_manifest.json",
        {
            "method_id": METHOD,
            "config": config.model_dump(),
            "encoder_path": str(checkpoint.resolve()),
            "encoder_files": {
                k: v for k, v in checkpoint_record["files"].items() if k != "training_state.pt"
            },
            "files": {
                name: file_hash(directory / name)
                for name in ["classifier.joblib", "label_map.json"]
            },
            "probabilities": "uncalibrated; saved class order; no Other/rejection threshold",
            "portability": "copy encoder/tokenizer files too; update encoder_path deliberately; CPU may be selected explicitly at load",
        },
    )


def load_bundle(path: Path, device: str | None = None, encoder: Any | None = None):
    """Trusted local joblib only. Verify all encoder/classifier inputs before loading."""
    record = json.loads(path.read_text())
    if record["method_id"] != METHOD:
        raise ValueError("Not a Method 04 bundle")
    checkpoint = Path(record["encoder_path"])
    for root, files in [(path.parent, record["files"]), (checkpoint, record["encoder_files"])]:
        for name, checksum in files.items():
            if Path(name).name != name or file_hash(root / name) != checksum:
                raise ValueError("Bundle checksum/path mismatch")
    config = MetricConfig.model_validate(record["config"])
    if device:
        config = config.model_copy(
            update={"encoder": config.encoder.model_copy(update={"device": device})}
        )
    classifier = joblib.load(path.parent / "classifier.joblib")
    if list(classifier.classes_) != json.loads((path.parent / "label_map.json").read_text()):
        raise ValueError("Class/probability ordering differs")
    actual = encoder if encoder is not None else AdaptedEncoder(config, checkpoint)
    return classifier, actual, record


def subset_reports(dev, predicted, labels, directory):
    for field in ["data_provenance", "truncated", "template_overlap"]:
        rows, categories = [], []
        for value, subset in dev.groupby(field):
            positions = dev.index.get_indexer(subset.index)
            scores, per_category, _ = evaluate(subset, predicted[positions], labels)
            supported = per_category[per_category.supported]
            rows.append(
                {
                    "group": str(value),
                    **scores,
                    "fixed_23_macro_f1": scores["macro_f1"],
                    "true_supported_macro_f1": float(supported.f1.mean()),
                    "true_supported_categories": supported.category.tolist(),
                }
            )
            categories.append(per_category.assign(group=str(value)))
        pd.DataFrame(rows).to_csv(directory / f"{field}_metrics.csv", index=False)
        pd.concat(categories).to_csv(directory / f"{field}_per_category_metrics.csv", index=False)


def fit_train_classifier(
    config: MetricConfig,
    settings: dict[str, Any],
    vectors: np.ndarray,
    train: pd.DataFrame,
) -> Any:
    """The fit boundary rejects Development/Test records even in direct calls."""
    if not train.split.eq("Train").all() or not train.creator_role.eq("pool").all():
        raise ValueError("Classifier fitting accepts pool Train only")
    if len(vectors) != len(train):
        raise ValueError("Train vector/label alignment differs")
    classifier = LogisticRegression(
        **settings,
        solver=config.solver,
        tol=config.tolerance,
        max_iter=config.max_iter,
        random_state=config.seed,
    )
    return classifier.fit(vectors, train.category)


def classify(config, data, audit, cache_dir, run, directory, *, tune=False):
    """Full Train is preserved even when some captions cannot form triplets."""
    checkpoint = final_checkpoint(run, config)
    vectors, mapping, cache = load_vectors(cache_dir, data.post_id.tolist())
    context = cache["identity"]["dataset_context"]
    if (
        context.get("method_id") != METHOD
        or context["dataset_hash"] != config.expected_dataset_hash
        or context["split_hash"] != config.expected_split_hash
        or context["adapted_weights_sha256"] != file_hash(checkpoint / "model.safetensors")
    ):
        raise ValueError("Adapted cache does not match this completed encoder and dataset")
    if not mapping.post_id.equals(data.post_id) or not mapping.split.equals(data.split):
        raise ValueError("Post-ID/split cache alignment differs")
    labels = sorted(data.category.unique())
    train_mask, dev_mask = data.split.eq("Train"), data.split.eq("Development")
    train, dev = data[train_mask], data[dev_mask].copy()
    dev["truncated"] = mapping.loc[dev_mask, "truncated"].to_numpy()
    dev["template_overlap"] = dev.template_hash.isin(set(train.template_hash))
    manifest = {
        "method_id": METHOD,
        "status": "running",
        "dataset_hash": config.expected_dataset_hash,
        "split_hash": config.expected_split_hash,
        "taxonomy_id": "category_taxonomy_v1_23",
        "cache_key": cache["cache_key"],
        "cache_dir": str(cache_dir),
        "run_type": "independent_six_candidate_tune" if tune else "fixed_classifier_comparison",
        "encoder_run": str(run),
        "evaluation_split": "Development",
        "test_access": False,
        **provenance(),
    }
    atomic_json(directory / "manifest.json", manifest)
    atomic_json(directory / "config.json", config.model_dump())
    atomic_json(
        directory / "embedding_cache_reference.json",
        {"path": str(cache_dir), "cache_key": cache["cache_key"]},
    )
    trials, best = [], None
    for i, settings in enumerate(candidate_settings(config, tune)):
        started = time.perf_counter()
        with (
            threadpool_limits(limits=config.threads),
            warnings.catch_warnings(record=True) as caught,
        ):
            warnings.simplefilter("always")
            classifier = fit_train_classifier(config, settings, vectors[train_mask], train)
        fit_seconds = time.perf_counter() - started
        if list(classifier.classes_) != labels:
            raise ValueError("Original taxonomy ordering differs")
        started = time.perf_counter()
        probabilities = classifier.predict_proba(vectors[dev_mask])
        predicted = np.asarray(labels)[probabilities.argmax(axis=1)]
        prediction_seconds = time.perf_counter() - started
        scores, per_category, matrix = evaluate(dev, predicted, labels)
        converged = not any(issubclass(w.category, ConvergenceWarning) for w in caught)
        trial = {
            "candidate": i,
            **settings,
            **scores,
            "converged": converged,
            "fit_seconds": fit_seconds,
            "cached_prediction_seconds": prediction_seconds,
            "warnings": [str(w.message) for w in caught],
        }
        trials.append(trial)
        atomic_json(directory / "candidate_attempts.json", trials)
        if converged and (best is None or scores["macro_f1"] > best[0]):
            best = (
                scores["macro_f1"],
                classifier,
                settings,
                scores,
                per_category,
                matrix,
                predicted,
                probabilities,
                trial,
            )
    if best is None:
        manifest.update(status="failed", reason="No converged classifier")
        atomic_json(directory / "manifest.json", manifest)
        raise ValueError("No converged classifier; inspect warnings")
    _, classifier, settings, scores, per_category, matrix, predicted, probabilities, trial = best
    encoder = AdaptedEncoder(config, checkpoint)
    sample = dev.original_caption.head(config.inference_benchmark_size).tolist()
    encoder.synchronize()
    started = time.perf_counter()
    predict_captions(classifier, encoder, sample)
    inference_seconds = time.perf_counter() - started
    predictions = dev.copy().rename(columns={"category": "true_category"})
    predictions["predicted_category"] = predicted
    predictions["correctness"] = predictions.true_category.eq(predicted)
    for i, label in enumerate(labels):
        predictions[f"probability__{label}"] = probabilities[:, i]
    predictions.to_parquet(directory / "predictions.parquet", index=False)
    per_category.to_csv(directory / "per_category_metrics.csv", index=False)
    subset_reports(dev, predicted, labels, directory)
    majority, _, _ = evaluate(dev, [train.category.mode().iloc[0]] * len(dev), labels)
    metrics = {
        "selected": scores,
        "majority_baseline": majority,
        "nutrition": nutrition_metrics(dev, predicted, per_category),
        "runtime": {
            "classifier_fit_seconds": trial["fit_seconds"],
            "classifier_search_seconds": sum(t["fit_seconds"] for t in trials),
            "cached_prediction_seconds": trial["cached_prediction_seconds"],
            "embedding_generation_seconds": cache["embedding_seconds"],
            "encoder_loading_seconds": encoder.loading_seconds,
            "raw_caption_inference_seconds": inference_seconds,
            "raw_caption_inference_count": len(sample),
            "raw_caption_scope": "cleaning/prefix/encoder/predict_proba; warm loaded model; no cold load",
            "encoder_bytes": sum(
                p.stat().st_size for p in checkpoint.iterdir() if p.is_file() and p.suffix != ".pt"
            ),
        },
    }
    save_bundle(directory, classifier, config, checkpoint)
    metrics["runtime"]["total_inference_bytes"] = (
        metrics["runtime"]["encoder_bytes"] + (directory / "classifier.joblib").stat().st_size
    )
    atomic_json(directory / "metrics.json", metrics)
    pd.DataFrame(trials).to_csv(directory / "tuning_results.csv", index=False)
    write_report(
        directory,
        metrics,
        per_category,
        matrix,
        predictions,
        pd.DataFrame(trials),
        audit,
        settings,
        audit["limitations"]
        + [
            "Triplet labels do not guarantee semantic similarity or campaign retrieval quality.",
            "Sequential Development selection and small public/rare-category support limit conclusions.",
        ],
        30,
    )
    (directory / "summary.md").write_text(
        f"Method 04: {manifest['run_type']}. Development only; fixed original 23 labels.\n"
        f"Selected settings: {settings}. Metrics: {scores}.\n"
        "See provenance, truncation and template-overlap tables; probabilities are uncalibrated.\n"
    )
    manifest.update(
        status="complete",
        selected_settings=settings,
        artifacts={
            p.name: file_hash(p)
            for p in directory.iterdir()
            if p.is_file() and p.name != "manifest.json"
        },
    )
    atomic_json(directory / "manifest.json", manifest)
    return directory
