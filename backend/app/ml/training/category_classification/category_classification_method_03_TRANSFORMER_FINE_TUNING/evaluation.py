"""Shared fixed-23 metrics plus explicitly named supported-category subset metrics."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch

from app.ml.evaluation.category_classification import evaluate
from app.ml.training.category_classification.config import file_hash, local_path

from .config import TransformerConfig
from .data import collate, validate_labels
from .loss import denominator, loss_sum
from .runtime import synchronize


def predict_frame(
    model: torch.nn.Module,
    tokenizer: Any,
    data: pd.DataFrame,
    labels: list[str],
    max_length: int,
    batch_size: int,
    device: str,
    weights: torch.Tensor,
) -> tuple[np.ndarray, np.ndarray, float, float]:
    validate_labels(labels)
    model.eval()
    probabilities = []
    numerator, normalizer = 0.0, 0.0
    synchronize(device)
    started = time.perf_counter()
    with torch.inference_mode():
        for start in range(0, len(data), batch_size):
            inputs, targets = collate(
                data,
                list(range(start, min(start + batch_size, len(data)))),
                tokenizer,
                labels,
                max_length,
                device,
            )
            logits = model(**inputs).logits
            numerator += float(loss_sum(logits, targets, weights).cpu())
            normalizer += float(denominator(targets, weights).cpu())
            probabilities.append(logits.softmax(-1).cpu().numpy())
    synchronize(device)
    values = np.concatenate(probabilities)
    predicted = np.array(labels)[values.argmax(-1)]
    return predicted, values, numerator / normalizer, time.perf_counter() - started


def breakdowns(
    data: pd.DataFrame, predicted: np.ndarray, labels: list[str], field: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows, categories = [], []
    for value, subset in data.groupby(field, dropna=False):
        score, per_category, _ = evaluate(
            subset, predicted[data.index.get_indexer(subset.index)], labels
        )
        score["macro_f1_fixed_23"] = score.pop("macro_f1")
        score["macro_f1_true_supported_categories"] = float(
            per_category.loc[per_category.supported, "f1"].mean()
        )
        score["represented_categories"] = per_category.loc[
            per_category.supported, "category"
        ].tolist()
        rows.append({"group_field": field, "group": str(value), **score})
        categories.append(per_category.assign(group_field=field, group=str(value)))
    return pd.DataFrame(rows), pd.concat(categories, ignore_index=True)


def nutrition(
    data: pd.DataFrame, predicted: np.ndarray, per_category: pd.DataFrame
) -> dict[str, Any]:
    actual = data.category.eq("nutrition").to_numpy()
    guesses = predicted == "nutrition"
    return {
        **per_category.set_index("category").loc["nutrition"].to_dict(),
        "false_positives": int((~actual & guesses).sum()),
        "false_negatives": int((actual & ~guesses).sum()),
    }


def archive_references(config: TransformerConfig, labels: list[str]) -> pd.DataFrame:
    tables = []
    for method, path in [
        ("Method01", config.method01_archive),
        ("Method02", config.method02_archive),
    ]:
        root = local_path(path)
        checks = {
            name: checksum
            for checksum, name in (
                line.split("  ", 1) for line in (root / "CHECKSUMS.sha256").read_text().splitlines()
            )
        }
        for name in ["archive_manifest.json", "comparison.csv"]:
            if file_hash(root / name) != checks.get(name):
                raise ValueError("Archived comparison integrity mismatch: " + str(root / name))
        manifest = json.loads((root / "archive_manifest.json").read_text())
        fingerprint = manifest.get("fingerprints", {})
        dataset_hash = fingerprint.get("dataset_sha256", manifest.get("dataset_sha256"))
        split_hash = fingerprint.get("split_sha256", manifest.get("split_sha256"))
        archive_labels = manifest.get("taxonomy", {}).get("labels", manifest.get("labels"))
        if (
            dataset_hash != config.expected_dataset_hash
            or split_hash != config.expected_split_hash
            or archive_labels != labels
        ):
            raise ValueError("Archived dataset/split/taxonomy differs")
        table = pd.read_csv(root / "comparison.csv")
        if method == "Method02":
            table = table[table.candidate.eq("frozen_e5_logistic_regression")].copy()
            table["source_run"] = manifest["runs"]["tune"]
        else:
            table["source_run"] = table.run_id
        table["archive_reference"] = str(root)
        table["approach"] = method
        tables.append(table)
    result = pd.concat(tables, ignore_index=True)
    result["errors"] = (result.development_posts * (1 - result.accuracy)).round().astype("Int64")
    return result


def archived_category_metrics(config: TransformerConfig, labels: list[str]) -> pd.DataFrame:
    """Read earlier per-category evidence with hashes, without recomputing predictions."""
    archive_references(config, labels)
    tables = []
    for method, raw in [
        ("Method01", config.method01_archive),
        ("Method02", config.method02_archive),
    ]:
        root = local_path(raw)
        record = json.loads((root / "archive_manifest.json").read_text())
        checks = {
            name: checksum
            for checksum, name in (
                line.split("  ", 1) for line in (root / "CHECKSUMS.sha256").read_text().splitlines()
            )
        }
        references = (
            {key: value["per_category_metrics_path"] for key, value in record["models"].items()}
            if method == "Method01"
            else {
                "frozen_e5_logistic_regression": str(
                    Path(record["repository_copy"])
                    / record["runs"]["tune"]
                    / "per_category_metrics.csv"
                )
            }
        )
        for model, relative in references.items():
            path = (root / relative).resolve()
            if not path.is_relative_to(root.resolve()) or file_hash(path) != checks.get(relative):
                raise ValueError("Archived per-category comparison integrity differs")
            table = pd.read_csv(path)
            if table.category.tolist() != labels:
                raise ValueError("Archived per-category ordering differs")
            tables.append(table.assign(approach=method, model=model))
    return pd.concat(tables, ignore_index=True)
