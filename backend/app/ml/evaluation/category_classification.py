"""Shared fixed-label classification metrics and escaped local reports."""

from __future__ import annotations

import base64
import html
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support


def evaluate(
    data: pd.DataFrame,
    predicted: list[str] | np.ndarray,
    labels: list[str],
) -> tuple[dict[str, Any], pd.DataFrame, np.ndarray]:
    """Fixed label ordering, zero_division=0; macro denominator never changes per model."""
    truth = data.category.to_numpy()
    precision, recall, f1, support = precision_recall_fscore_support(
        truth,
        predicted,
        labels=labels,
        zero_division=0,
    )
    per_category = pd.DataFrame(
        {
            "category": labels,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": support,
            "supported": support > 0,
        }
    )
    correct = pd.Series(truth == predicted, index=data.index)
    creator_accuracy = correct.groupby(data.creator_id).mean()
    metrics = {
        "evaluation_split": "Development",
        "macro_f1": float(f1.mean()),
        "accuracy": float(accuracy_score(truth, predicted)),
        "weighted_f1": float(np.average(f1, weights=support)),
        "creator_average_accuracy": float(creator_accuracy.mean()),
        "posts": len(data),
        "creators": len(creator_accuracy),
        "category_order": labels,
        "evaluated_categories": per_category.loc[per_category.supported, "category"].tolist(),
        "zero_division": 0,
        "zero_support_policy": "zero and explicitly flagged; included in macro denominator",
    }
    return metrics, per_category, confusion_matrix(truth, predicted, labels=labels)


def write_report(
    directory: Path,
    metrics: dict[str, Any],
    per_category: pd.DataFrame,
    matrix: np.ndarray,
    predictions: pd.DataFrame,
    tuning: pd.DataFrame,
    audit: dict[str, Any],
    parameters: dict[str, Any],
    limitations: list[str],
    error_examples: int,
    model_type: str = "logistic_regression",
    score_type: str = "probabilities",
) -> None:
    """Self-contained HTML with escaped caption text and embedded confusion image."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = per_category.category.tolist()
    sums = matrix.sum(axis=1, keepdims=True)
    normalised = np.divide(matrix, sums, out=np.zeros_like(matrix, dtype=float), where=sums != 0)
    for suffix, values in [("counts", matrix), ("normalised", normalised)]:
        pd.DataFrame(values, index=labels, columns=labels).to_csv(
            directory / f"confusion_matrix_{suffix}.csv",
            index_label="true_category",
        )
    fig, axes = plt.subplots(1, 2, figsize=(max(12, len(labels) * 0.9), max(6, len(labels) * 0.45)))
    for ax, values, title in zip(
        axes, [matrix, normalised], ["Counts", "Row-normalised"], strict=True
    ):
        image = ax.imshow(values, cmap="Blues", aspect="auto")
        ax.set(
            xticks=range(len(labels)),
            yticks=range(len(labels)),
            xticklabels=labels,
            yticklabels=labels,
            xlabel="Predicted category",
            ylabel="True category",
            title=title,
        )
        ax.tick_params(axis="x", rotation=90)
        fig.colorbar(image, ax=ax)
    fig.suptitle("Development confusion matrices")
    fig.tight_layout()
    fig.savefig(directory / "confusion_matrix.png", dpi=120)
    plt.close(fig)
    encoded = base64.b64encode((directory / "confusion_matrix.png").read_bytes()).decode()
    errors = predictions.loc[
        ~predictions.correctness,
        ["post_id", "creator_id", "original_caption", "true_category", "predicted_category"],
    ]
    errors.head(error_examples).to_csv(directory / "example_errors.csv", index=False)
    sections = [
        ("Dataset / split audit", pd.DataFrame([audit["splits"]]).to_html(escape=True)),
        (
            "Majority baseline versus selected candidate",
            pd.DataFrame(
                [
                    {"model": "majority", **metrics["majority_baseline"]},
                    {"model": "selected", **metrics["selected"]},
                ]
            )
            .drop(
                columns=["category_order", "evaluated_categories", "zero_support_policy"],
                errors="ignore",
            )
            .to_html(index=False, escape=True),
        ),
        ("Tuning leaderboard (Development)", tuning.to_html(index=False, escape=True)),
        ("Per-category Development metrics", per_category.to_html(index=False, escape=True)),
        ("Selected settings", "<pre>" + html.escape(str(parameters)) + "</pre>"),
        ("Runtime and boundaries", "<pre>" + html.escape(str(metrics["runtime"])) + "</pre>"),
        (
            "Example Development errors",
            errors.head(error_examples).to_html(index=False, escape=True),
        ),
        (
            "Limitations",
            "<ul>" + "".join("<li>" + html.escape(x) + "</li>" for x in limitations) + "</ul>",
        ),
    ]
    document = """<!doctype html><html lang="en"><meta charset="utf-8">
<title>BrandBridge category classification — Development</title>
<style>body{font:15px system-ui;margin:32px;line-height:1.5;color:#172033}
table{border-collapse:collapse;display:block;overflow:auto}td,th{padding:7px;border:1px solid #ccc}
pre{white-space:pre-wrap;overflow-wrap:anywhere}img{max-width:100%}h1,h2{color:#163957}</style>
<h1>BrandBridge category classification — Development results</h1>
<p>Train-only fitted pipeline. No final Test evaluation or Train + Development refit.</p>"""
    document += "".join(f"<h2>{title}</h2>{body}" for title, body in sections)
    document += (
        "<p>Model: "
        + html.escape(model_type)
        + "; native output: "
        + html.escape(score_type)
        + ". Decision scores are uncalibrated margins, not probabilities. No calibration was applied.</p>"
    )
    document += f'<h2>Confusion matrices</h2><img alt="Development confusion matrices" src="data:image/png;base64,{encoded}"></html>'
    (directory / "report.html").write_text(document, encoding="utf-8")
