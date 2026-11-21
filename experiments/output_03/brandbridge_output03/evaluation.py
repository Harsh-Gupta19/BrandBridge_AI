"""Fixed-label metrics, routing diagnostics and creator bootstrap on Validation only."""

from __future__ import annotations

from collections import Counter

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)

from .config import CLASSES, ISO


def basic(rows, *, predicted_key="language_group"):
    if not rows:
        return {
            "n_eval": 0,
            "macro_f1": None,
            "accuracy": None,
            "reason": "no_eligible_rows",
            "per_class": [],
            "confusion": None,
        }
    truth = [CLASSES.index(r["true_language_group"]) for r in rows]
    predicted = [
        CLASSES.index(r[predicted_key]) if r.get(predicted_key) in CLASSES else 4
        for r in rows
    ]
    precision, recall, f1, support = precision_recall_fscore_support(
        truth, predicted, labels=list(range(4)), zero_division=0
    )
    return {
        "n_eval": len(rows),
        "macro_f1": float(
            f1_score(
                truth,
                predicted,
                labels=list(range(4)),
                average="macro",
                zero_division=0,
            )
        ),
        "accuracy": float(accuracy_score(truth, predicted)),
        "per_class": [
            {
                "class_id": i,
                "name": name,
                "precision": float(precision[i]),
                "recall": float(recall[i]),
                "f1": float(f1[i]),
                "support": int(support[i]),
                "creator_support": len(
                    {r["creator_id"] for r in rows if r["true_language_group"] == name}
                ),
                "undefined_precision": not any(p == i for p in predicted),
                "undefined_recall": not bool(support[i]),
            }
            for i, name in enumerate(CLASSES[:4])
        ],
        "confusion": confusion_matrix(truth, predicted, labels=list(range(5))).tolist(),
        "confusion_labels": CLASSES,
    }


def bootstrap(rows, config, other=None):
    """Resample creator groups with replacement; keep all four labels fixed.

    No valid coverage -> interval unavailable; do not invent confidence. Paired
    differences use identical resamples and exact post-ID alignment.
    """
    if other is not None and [r["post_id"] for r in other] != [
        r["post_id"] for r in rows
    ]:
        raise ValueError("Paired bootstrap requires aligned post IDs")
    groups = sorted({r["creator_id"] for r in rows})
    true = np.array([CLASSES.index(r["true_language_group"]) for r in rows])
    np.array(
        [
            CLASSES.index(r["language_group"])
            if r.get("language_group") in CLASSES
            else 4
            for r in rows
        ]
    )
    if len(groups) < 2 or set(true.tolist()) != {0, 1, 2, 3}:
        return {
            "interval": None,
            "reason": "too_few_creators_or_absent_class_coverage",
            "n_groups": len(groups),
        }

    def matrices(records):
        indexes = {g: i for i, g in enumerate(groups)}
        array = np.zeros((len(groups), 5, 5), dtype=np.int64)
        for r in records:
            y = CLASSES.index(r["true_language_group"])
            p = (
                CLASSES.index(r["language_group"])
                if r.get("language_group") in CLASSES
                else 4
            )
            array[indexes[r["creator_id"]], y, p] += 1
        return array

    def score(m):
        tp = np.diag(m)[:4]
        den = m.sum(axis=0)[:4] + m.sum(axis=1)[:4]
        return np.divide(2 * tp, den, out=np.zeros(4), where=den != 0).mean()

    matrix = matrices(rows)
    comparison = matrices(other) if other is not None else None
    rng = np.random.default_rng(config["seed"])
    scores, incomplete = [], 0
    for _ in range(config["bootstrap_resamples"]):
        sampled = rng.integers(0, len(groups), len(groups))
        m = matrix[sampled].sum(axis=0)
        incomplete += bool((m.sum(axis=1)[:4] == 0).any())
        value = score(m)
        if comparison is not None:
            value -= score(comparison[sampled].sum(axis=0))
        scores.append(float(value))
    return {
        "interval": np.quantile(scores, [0.025, 0.975]).tolist(),
        "n_groups": len(groups),
        "resamples": len(scores),
        "seed": config["seed"],
        "samples_missing_class_coverage": incomplete,
        "caveat": "Conditional on observed creators/reference labels; absent-class replicates retained with fixed labels.",
        "paired": other is not None,
    }


def calibration(rows, field):
    eligible = [r for r in rows if r["label_source"] == "MODEL"]
    bins = []
    for i in range(10):
        selected = [
            r
            for r in eligible
            if i / 10 <= max(r[field].values())
            and (max(r[field].values()) < (i + 1) / 10 or i == 9)
        ]
        if not selected:
            bins.append({"bin": i, "n": 0, "confidence": None, "accuracy": None})
            continue
        confidence = float(np.mean([max(r[field].values()) for r in selected]))
        # For raw calibration the raw argmax (not the constrained prediction) is correct.
        accuracy = float(
            np.mean(
                [
                    max(r[field], key=r[field].get) == r["true_language_group"]
                    for r in selected
                ]
            )
        )
        bins.append(
            {
                "bin": i,
                "n": len(selected),
                "confidence": confidence,
                "accuracy": accuracy,
            }
        )
    ece = (
        sum(b["n"] * abs(b["confidence"] - b["accuracy"]) for b in bins if b["n"])
        / len(eligible)
        if eligible
        else None
    )
    return {
        "n_eval": len(eligible),
        "ece": ece,
        "bins": bins,
        "definition": "Top-label ECE: 10 equal-width probability bins, weighted absolute bin accuracy minus confidence; MODEL rows only.",
    }


def evaluate(predictions, config, *, with_bootstrap=True):
    if any(r["split"] != "validation" for r in predictions):
        raise ValueError("Only Validation accepted by primary evaluation")
    primary = [
        r
        for r in predictions
        if r["primary_eligible"] and r["true_language_group"] in CLASSES[:4]
    ]
    result = basic(primary)
    result["reference"] = (
        "finalized workbook annotation pipeline; independent human review not assumed"
    )
    result["routing_policy_warning"] = (
        "Devanagari disallows English only; Hinglish/Hindi/Other remain allowed. Script is not language."
        if config.get("routing_version") == "devanagari_allow_hinglish_v2"
        else "Legacy Devanagari routing restricts to Hindi/Other even for true Hinglish. Script rules are policies, not linguistic guarantees."
    )
    result["confusion_rates"] = {}
    for source, target in [
        ("Hindi", "Hinglish"),
        ("Hinglish", "Hindi"),
        ("English", "Hinglish"),
        ("Hinglish", "English"),
    ]:
        subset = [r for r in primary if r["true_language_group"] == source]
        result["confusion_rates"][source + " -> " + target] = {
            "denominator": len(subset),
            "rate": sum(r["language_group"] == target for r in subset) / len(subset)
            if subset
            else None,
        }
    breakdowns = []
    for dimension in ["script", "word_bucket", "record_provenance"]:

        def value(r, dimension=dimension):
            if dimension == "word_bucket":
                n = len((r.get("raw_caption") or "").split())
                return "<=5" if n <= 5 else "6–20" if n <= 20 else ">20"
            return r.get(dimension) or "unknown"

        for label in sorted({value(r) for r in primary}):
            subset = [r for r in primary if value(r) == label]
            breakdowns.append(
                dict(
                    dimension=dimension,
                    value=label,
                    n=len(subset),
                    small_sample=len(subset) < 30,
                    creators=len({r["creator_id"] for r in subset}),
                    class_support=dict(
                        Counter(r["true_language_group"] for r in subset)
                    ),
                    **{
                        k: v
                        for k, v in basic(subset).items()
                        if k in ("accuracy", "macro_f1")
                    },
                )
            )
    result["breakdowns"] = breakdowns
    result["rule_audit"] = []
    for rule in ["gate_unclear", "no_letters", "other_indic_script"]:
        selected = [
            r
            for r in predictions
            if r["primary_eligible"]
            and r["true_language_group"] in CLASSES
            and r["rule_name"] == rule
        ]
        result["rule_audit"].append(
            {
                "rule": rule,
                "support": len(selected),
                "precision": sum(
                    r["language_group"] == r["true_language_group"] for r in selected
                )
                / len(selected)
                if selected
                else None,
            }
        )
    result["review"] = {
        name: {"n": len(selected), "accuracy": basic(selected)["accuracy"]}
        for name, selected in [
            ("inside", [r for r in primary if r["needs_review"]]),
            ("outside", [r for r in primary if not r["needs_review"]]),
        ]
    }
    result["review_rate"] = (
        sum(r["needs_review"] for r in primary) / len(primary) if primary else None
    )
    result["calibration"] = {
        k: calibration(primary, k) for k in ("raw_language_probs", "language_probs")
    }
    result["threshold_coverage"] = []
    model = [r for r in primary if r["label_source"] == "MODEL"]
    for threshold in np.arange(0, 1.01, 0.05):
        subset = [r for r in model if r["language_confidence"] >= threshold]
        result["threshold_coverage"].append(
            {
                "threshold": float(threshold),
                "accepted": len(subset),
                "model_rows": len(model),
                "coverage": len(subset) / len(model) if model else None,
                "accuracy": basic(subset)["accuracy"],
            }
        )
    unclear = [
        r
        for r in predictions
        if r["primary_eligible"] and r["true_language_group"] == "Unclear"
    ]
    result["unclear_audit"] = {
        "n": len(unclear),
        "caught": sum(r["language_group"] == "Unclear" for r in unclear),
        "catch_rate": sum(r["language_group"] == "Unclear" for r in unclear)
        / len(unclear)
        if unclear
        else None,
        "uncaught_predictions": [
            {
                "post_id": r["post_id"],
                "predicted": r["language_group"],
                "rule": r["rule_name"],
            }
            for r in unclear
            if r["language_group"] != "Unclear"
        ],
    }
    if with_bootstrap:
        result["creator_bootstrap"] = bootstrap(primary, config)
    return result


def iso_agreement(rows):
    result = []
    for split in ("train", "validation"):
        for code in sorted(
            {
                r.get("true_language_detail")
                for r in rows
                if r.get("true_language_detail") in ISO
            }
        ):
            selected = [
                r
                for r in rows
                if r["split"] == split and r.get("true_language_detail") == code
            ]
            result.append(
                {
                    "split": split,
                    "stored_code": code,
                    "n": len(selected),
                    "expected_compatibility_group": CLASSES[ISO[code]],
                    "predicted_counts": dict(
                        Counter(r["language_group"] for r in selected)
                    ),
                    "agreement": sum(
                        r["language_group"] == CLASSES[ISO[code]] for r in selected
                    )
                    / len(selected)
                    if selected
                    else None,
                }
            )
    return {
        "kind": "agreement only; not gold accuracy; not used for model selection",
        "cells": result,
    }
