"""Fixed-label validation metrics, explicit provenance strata and threshold tuning."""

import numpy as np

from .head_data import MULTI
from .head_hierarchy import predictions
from .schema import HEADS


def population(data, h, name):
    eligible = data["eligible"][h]
    if name == "public_observable_reference":
        return eligible & np.array(
            [r["record_provenance"] == "PUBLIC_OBSERVABLE" for r in data["rows"]],
            dtype=bool,
        )
    if name == "all_eligible_reference":
        return eligible
    if name == "non_human_reference":
        return eligible & ~data["human"][h]
    if name == "human_reviewed":
        return eligible & data["human"][h]
    if name == "weak_reference":
        return eligible & data["weak"][h] & ~data["human"][h]
    if name == "nonweak_proxy":
        return eligible & ~data["weak"][h] & ~data["human"][h]
    if name == "cleaner_proxy":
        return eligible & data["cleaner"][h] & ~data["human"][h]
    raise ValueError("explicit metric population required")


def single_metrics(truth, pred, k):
    support = np.bincount(truth, minlength=k)
    tp = np.array([np.sum((truth == j) & (pred == j)) for j in range(k)])
    fp = np.array([np.sum((truth != j) & (pred == j)) for j in range(k)])
    fn = support - tp
    den = 2 * tp + fp + fn
    f1 = np.divide(2 * tp, den, out=np.zeros(k, float), where=den > 0)
    return {
        "fixed_macro_f1": float(f1.mean()),
        "supported_macro_f1": float(f1[support > 0].mean())
        if (support > 0).any()
        else None,
        "adequate_support_macro_f1": float(f1[support >= 10].mean())
        if (support >= 10).any()
        else None,
        "fixed_denominator": k,
        "supported_denominator": int((support > 0).sum()),
        "adequate_support_denominator": int((support >= 10).sum()),
        "per_label_f1": f1.tolist(),
        "support": support.tolist(),
        "accuracy": float(np.mean(truth == pred)),
    }


def multi_metrics(truth, pred, mask):
    positive = truth > 0
    tp = (positive & pred & mask).sum(axis=0)
    fp = (~positive & pred & mask).sum(axis=0)
    fn = (positive & ~pred & mask).sum(axis=0)
    support = (positive & mask).sum(axis=0)
    den = 2 * tp + fp + fn
    f1 = np.divide(2 * tp, den, out=np.zeros(len(tp), float), where=den > 0)
    return {
        "fixed_macro_f1": float(f1.mean()),
        "micro_f1": float(2 * tp.sum() / den.sum()) if den.sum() else 0.0,
        "supported_macro_f1": float(f1[support > 0].mean())
        if (support > 0).any()
        else None,
        "adequate_support_macro_f1": float(f1[support >= 10].mean())
        if (support >= 10).any()
        else None,
        "fixed_denominator": len(tp),
        "supported_denominator": int((support > 0).sum()),
        "adequate_support_denominator": int((support >= 10).sum()),
        "per_label_f1": f1.tolist(),
        "support": support.tolist(),
        "per_label_n_eval": mask.sum(axis=0).tolist(),
    }


def evaluate(
    probabilities,
    data,
    available,
    thresholds=None,
    selection_population="non_human_reference",
):
    if data["split"] != "validation":
        raise ValueError(
            "run selection/threshold metrics are Validation-only; no Test scoring"
        )
    predicted = predictions(probabilities, thresholds or {}, data["labels"])
    strata = {}
    for name in dict.fromkeys(
        [
            selection_population,
            "human_reviewed",
            "weak_reference",
            "nonweak_proxy",
            "cleaner_proxy",
        ]
    ):
        report = {}
        for h in HEADS:
            mask = population(data, h, name)
            n = int(mask.sum())
            usable = (
                available[h] and n > 0 and (h != "subcategory" or available["category"])
            )
            if not usable:
                report[h] = {
                    "available": False,
                    "n_eval": n,
                    "reason": "unavailable_head_or_parent_or_population",
                }
                continue
            result = (
                multi_metrics(
                    data["y"][h][mask], predicted[h][mask], data["mask"][h][mask]
                )
                if h in MULTI
                else single_metrics(
                    data["y"][h][mask], predicted[h][mask], len(data["labels"][h])
                )
            )
            report[h] = {"available": True, "n_eval": n, **result}
        values = [
            report[h].get("micro_f1" if h == "subject_tags" else "fixed_macro_f1")
            for h in HEADS
        ]
        strata[name] = {
            "heads": report,
            "combined_score": float(np.mean(values))
            if all(v is not None for v in values)
            else None,
        }
    return {
        "selection_population": selection_population,
        "primary": strata[selection_population],
        "strata": strata,
        "parent_policy": "predicted unless explicitly labelled oracle secondary",
        "threshold_policy": "per-label >= threshold; styles cap2 by probability then lexicographic ID; true-parent observation masks define known metric elements",
    }


def tune_thresholds(
    probabilities, data, available, selection_population="non_human_reference"
):
    if data["split"] != "validation":
        raise ValueError("threshold tuning is Validation-only")
    thresholds = {}
    details = {}
    for h in MULTI:
        values = []
        notes = []
        rows = population(data, h, selection_population)
        for j, label in enumerate(data["labels"][h]):
            known = rows & data["mask"][h][:, j]
            truth = data["y"][h][known, j] > 0
            p = probabilities[h][known, j]
            positives = int(truth.sum())
            best = 0.5
            score = -1.0
            if positives >= 20 and available[h]:
                for t in np.arange(1, 20) / 20:
                    pred = p >= t
                    tp = np.sum(pred & truth)
                    den = 2 * tp + np.sum(pred & ~truth) + np.sum(~pred & truth)
                    f = 2 * tp / den if den else 0.0
                    if f >= score:
                        score = float(f)
                        best = float(t)
            values.append(best)
            notes.append(
                {
                    "label": label,
                    "n_eval": int(known.sum()),
                    "eligible_positives": positives,
                    "threshold": best,
                    "fallback": positives < 20 or not available[h],
                    "binary_validation_f1": None if score < 0 else score,
                }
            )
        thresholds[h] = values
        details[h] = notes
    return thresholds, details
