"""Deterministic saved-model diagnostics and blind-review selection; no fitting."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd
from scipy.special import softmax

from app.ml.training.category_classification.config import digest


def verify_probabilities(
    predictions: pd.DataFrame, classes: list[str], recomputed: np.ndarray
) -> None:
    """Fail rather than infer anonymous probability-column order."""
    columns = [c for c in predictions if c.startswith("probability__")]
    if columns != [f"probability__{label}" for label in classes]:
        raise ValueError("Saved probability ordering does not match model.classes_")
    values = predictions[columns].to_numpy()
    if not np.isfinite(values).all() or not np.allclose(values.sum(axis=1), 1):
        raise ValueError("Invalid saved probability values")
    if not np.allclose(values, recomputed, atol=1e-10, rtol=1e-8):
        raise ValueError("Saved probabilities differ from the selected model")
    if not np.array_equal(np.array(classes)[values.argmax(axis=1)], predictions.predicted_category):
        raise ValueError("Saved predicted labels differ from probability maxima")


def linear_contributions(
    feature_indices: np.ndarray,
    feature_values: np.ndarray,
    names: np.ndarray,
    coefficients: np.ndarray,
    intercept: float,
    top: int = 12,
) -> dict[str, Any]:
    """Exact additive logit decomposition, not a causal account of the caption."""
    products = coefficients[feature_indices] * feature_values
    entries = [
        {
            "feature": str(names[i]),
            "tfidf": float(value),
            "coefficient": float(coefficients[i]),
            "contribution": float(product),
        }
        for i, value, product in zip(feature_indices, feature_values, products, strict=True)
    ]
    return {
        "intercept": float(intercept),
        "all_feature_contributions_sum": float(products.sum()),
        "reconstructed_logit": float(intercept + products.sum()),
        "positive": sorted(
            [x for x in entries if x["contribution"] > 0],
            key=lambda x: (-x["contribution"], x["feature"]),
        )[:top],
        "negative": sorted(
            [x for x in entries if x["contribution"] < 0],
            key=lambda x: (x["contribution"], x["feature"]),
        )[:top],
        "nonzero_features": len(entries),
    }


def deterministic_sample(frame: pd.DataFrame, count: int, seed: int) -> pd.DataFrame:
    """Order by a seed/post-ID digest; input row order never changes the sample."""
    return (
        frame.assign(_rank=frame.post_id.map(lambda value: digest([seed, str(value)])))
        .sort_values(["_rank", "post_id"])
        .head(count)
        .drop(columns="_rank")
    )


def review_sample(
    development: pd.DataFrame, train: pd.DataFrame, seed: int, per_stratum: int = 2
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stratify for review coverage, not a representative accuracy estimate.

    Correct/error selection status and model output remain in a separate companion.
    Original label is retained as requested; the review is model-blind, not label-blind.
    """
    selected = []
    for _, group in development.groupby(
        ["true_category", "data_provenance", "correctness"], dropna=False
    ):
        selected.append(deterministic_sample(group, per_stratum, seed))
    sampled = pd.concat(selected).sort_values("post_id").copy()
    sampled["review_id"] = sampled.post_id.map(
        lambda value: digest(["review", seed, str(value)])[:20]
    )
    sampled["category_data_band"] = sampled.true_category.map(train.category.value_counts()).map(
        lambda value: "rare_train_under_200" if value < 200 else "common_train_200_plus"
    )
    blind = sampled[
        [
            "review_id",
            "post_id",
            "creator_id",
            "true_category",
            "original_caption",
            "data_provenance",
            "category_data_band",
        ]
    ].rename(columns={"true_category": "original_label"})
    for field in [
        "reviewer_label",
        "ambiguity",
        "insufficient_text",
        "rationale",
        "reviewer_identity",
    ]:
        blind[field] = ""
    companion = sampled[
        [
            "review_id",
            "post_id",
            "true_category",
            "predicted_category",
            "correctness",
            *[c for c in sampled if c.startswith("probability__")],
        ]
    ]
    return blind, companion


def nutrition_diagnostics(
    pipeline: Any,
    development: pd.DataFrame,
    seed: int,
    per_kind: int = 12,
) -> tuple[pd.DataFrame, dict[str, Any], pd.DataFrame, pd.DataFrame]:
    """Inspect the existing fitted word model without modifying its state."""
    vectorizer = pipeline.named_steps["tfidf"]
    if not hasattr(pipeline, "predict_proba"):
        raise ValueError(
            "Probability-based diagnostics are unavailable for uncalibrated Linear SVM"
        )
    classifier = pipeline.named_steps["classifier"]
    if getattr(vectorizer, "analyzer", None) != "word":
        raise ValueError("This diagnostic requires the existing word-only fitted pipeline")
    classes = list(classifier.classes_)
    nutrition_index = classes.index("nutrition")
    cleaned = pipeline.named_steps["cleaning"].transform(development.original_caption.tolist())
    matrix = vectorizer.transform(cleaned).tocsr()
    logits = classifier.decision_function(matrix)
    probabilities = classifier.predict_proba(matrix)
    verify_probabilities(development, classes, probabilities)
    if not np.allclose(softmax(logits, axis=1), probabilities):
        raise ValueError(
            "Model probability/logit relation differs from expected multinomial softmax"
        )
    zeros = np.diff(matrix.indptr) == 0
    data = development.reset_index(drop=True).copy()
    data["zero_features"] = zeros
    true = data.true_category.eq("nutrition")
    predicted = data.predicted_category.eq("nutrition")
    kinds = {
        "false_positive": data[predicted & ~true],
        "false_negative": data[true & ~predicted],
        "true_positive": data[true & predicted],
    }
    diagnostic_rows = []
    feature_names = vectorizer.get_feature_names_out()
    tokenizer = vectorizer.build_tokenizer()
    preprocessor = vectorizer.build_preprocessor()
    coverage = []
    for text in cleaned:
        tokens = tokenizer(preprocessor(text))
        recognised = sum(token in vectorizer.vocabulary_ for token in tokens)
        coverage.append(
            {
                "word_token_occurrences": len(tokens),
                "recognised_word_token_occurrences": recognised,
                "recognised_word_token_fraction": recognised / len(tokens) if tokens else 0.0,
            }
        )
    for kind, subset in kinds.items():
        for i in deterministic_sample(subset, per_kind, seed).index:
            row = data.loc[i]
            top_three = sorted(
                range(len(classes)), key=lambda k: (-probabilities[i, k], classes[k])
            )[:3]
            x = matrix.getrow(i)
            nutrition = linear_contributions(
                x.indices,
                x.data,
                feature_names,
                classifier.coef_[nutrition_index],
                classifier.intercept_[nutrition_index],
            )
            prediction_index = classes.index(row.predicted_category)
            prediction_contributions = linear_contributions(
                x.indices,
                x.data,
                feature_names,
                classifier.coef_[prediction_index],
                classifier.intercept_[prediction_index],
            )
            true_index = classes.index(row.true_category)
            true_contributions = linear_contributions(
                x.indices,
                x.data,
                feature_names,
                classifier.coef_[true_index],
                classifier.intercept_[true_index],
            )
            if not np.isclose(nutrition["reconstructed_logit"], logits[i, nutrition_index]):
                raise ValueError("Nutrition contribution decomposition failed")
            diagnostic_rows.append(
                {
                    "diagnostic_kind": kind,
                    "post_id": row.post_id,
                    "creator_id": row.creator_id,
                    "true_category": row.true_category,
                    "predicted_category": row.predicted_category,
                    "data_provenance": row.data_provenance,
                    "label_provenance": row.label_provenance,
                    "original_caption": row.original_caption,
                    "processed_caption": cleaned[i],
                    **coverage[i],
                    "zero_features": bool(zeros[i]),
                    "top_three_category_probabilities": json.dumps(
                        [
                            {
                                "category": classes[k],
                                "probability": float(probabilities[i, k]),
                                "logit": float(logits[i, k]),
                            }
                            for k in top_three
                        ]
                    ),
                    "nutrition_intercept": nutrition["intercept"],
                    "nutrition_logit": float(logits[i, nutrition_index]),
                    "nutrition_minus_true_class_logit": float(
                        logits[i, nutrition_index] - logits[i, true_index]
                    ),
                    "true_class_feature_contributions": json.dumps(
                        true_contributions, ensure_ascii=False
                    ),
                    "nutrition_feature_contributions": json.dumps(nutrition, ensure_ascii=False),
                    "predicted_class_feature_contributions": json.dumps(
                        prediction_contributions, ensure_ascii=False
                    ),
                }
            )
    coefficients = pd.DataFrame(
        {"feature": feature_names, "coefficient": classifier.coef_[nutrition_index]}
    ).sort_values(["coefficient", "feature"], ascending=[False, True])
    leading = pd.concat(
        [
            coefficients.head(30).assign(direction="positive"),
            coefficients.tail(30)
            .sort_values(["coefficient", "feature"])
            .assign(direction="negative"),
        ]
    )
    zero_counts = pd.concat(
        [
            data.groupby("true_category")
            .zero_features.sum()
            .rename_axis("category")
            .reset_index(name="zero_feature_captions")
            .assign(kind="true_category"),
            data.groupby("predicted_category")
            .zero_features.sum()
            .rename_axis("category")
            .reset_index(name="zero_feature_captions")
            .assign(kind="predicted_category"),
        ],
        ignore_index=True,
    )
    coverage_frame = pd.DataFrame(coverage)
    coverage_frame["nutrition_status"] = np.select(
        [predicted & ~true, true & ~predicted, true & predicted],
        ["false_positive", "false_negative", "true_positive"],
        default="other",
    )
    coverage_summary = (
        coverage_frame.groupby("nutrition_status")
        .agg(
            posts=("recognised_word_token_fraction", "size"),
            mean_recognised_fraction=("recognised_word_token_fraction", "mean"),
            median_recognised_fraction=("recognised_word_token_fraction", "median"),
        )
        .reset_index()
        .to_dict("records")
    )
    stats = {
        "actual_positives": int(true.sum()),
        "predicted_positives": int(predicted.sum()),
        "true_positives": int((true & predicted).sum()),
        "false_positives": int((~true & predicted).sum()),
        "false_negatives": int((true & ~predicted).sum()),
        "zero_feature_captions": int(zeros.sum()),
        "probability_order_verified": True,
        "probability_category_order": classes,
        "word_features": len(feature_names),
        "nutrition_intercept": float(classifier.intercept_[nutrition_index]),
        "coverage_summary": coverage_summary,
        "coverage_definition": "occurrences of tokenizer word/emoji tokens found as unigram keys in fitted vocabulary / all token occurrences; no-token captions=0; bigrams not counted here",
        "contribution_definition": "class logit = intercept + sum(TF-IDF value * coefficient); positive/negative top lists are truncated but summed contribution includes every active feature; not causal explanations",
        "leading_positive_coefficients": leading[leading.direction == "positive"]
        .head(12)
        .to_dict("records"),
    }
    return pd.DataFrame(diagnostic_rows), stats, leading, zero_counts
