"""CPU-only fixed-taxonomy metrics with explicit undefined and ranking conventions."""

import numpy as np

from .head_hierarchy import predictions
from .schema import HEADS

MULTI = ("subject_tags", "editorial_format")
SCALARS = (
    "primary",
    "accuracy",
    "weighted_f1",
    "fixed_macro_f1",
    "micro_f1",
    "supported_macro_f1",
    "support10_macro_f1",
    "top3_accuracy",
    "log_loss",
    "ece10",
    "samples_f1",
    "precision_at1",
    "precision_at3",
    "recall_at3",
    "hamming_loss",
    "lrap",
    "exact_match",
    "mean_predicted_labels",
    "mean_true_labels",
    "predicted_nonempty_share",
    "true_nonempty_share",
    "conditional_accuracy",
    "end_to_end_accuracy",
    "structural_consistency",
    "out_of_category_rate",
)
METRIC_CONTRACT = {
    "version": "output01_validation_metrics_v1",
    "primary_population": "all_known_eligible_rows_per_head",
    "primary_metrics": {
        "category": "fixed14_macro_f1",
        "subcategory": "fixed74_macro_f1",
        "subject_tags": "micro_f1",
        "editorial_format": "fixed16_macro_f1",
        "intent": "fixed7_macro_f1",
    },
    "zero_division_f1": 0,
    "log_loss_probability_clip": 1e-15,
    "ece_bins": 10,
    "samples_f1_both_empty": 1,
    "lrap_true_empty": "excluded; number excluded disclosed",
    "lrap_scope": "all observed labels, including zero constrained probabilities, ties use >= scores",
    "precision_at_k_denominator": "eligible-k = min(k, observed AND predicted-parent-allowed candidate count)",
    "recall_true_empty": "excluded; denominator is all observed true positives including home-tags suppressed by wrong parent",
    "ranking_no_candidate": "excluded from precision; recall is0 for nonempty truth with no candidates",
    "ranking_ties": "descending full constrained probability, then lexicographic label ID",
    "probability_metrics": "unavailable for whole eligible population if any row has no normalized distribution; no silent row dropping",
    "review_threshold": 0.5,
    "review_calibrated": False,
    "min_breakdown_rows": 30,
    "bootstrap_seed": 42,
    "bootstrap_resamples": 1000,
    "bootstrap_group": "identity_component_id",
}


def pop(data, h, name):
    m = data["eligible"][h]
    if name == "public_observable_reference":
        return m & np.array(
            [r["record_provenance"] == "PUBLIC_OBSERVABLE" for r in data["rows"]],
            dtype=bool,
        )
    if name == "all_eligible_reference":
        return m.copy()
    if name == "human_reviewed":
        return m & data["human"][h]
    if name == "non_human_reference":
        return m & ~data["human"][h]
    if name == "weak_reference":
        return m & data["weak"][h] & ~data["human"][h]
    if name == "nonweak_proxy":
        return m & ~data["weak"][h] & ~data["human"][h]
    if name == "cleaner_proxy":
        return m & data["cleaner"][h] & ~data["human"][h]
    raise ValueError("unknown explicit report population")


def divide(a, b):
    return np.divide(
        a, b, out=np.zeros_like(np.asarray(a), dtype=float), where=np.asarray(b) > 0
    )


def structure(data, p, pred):
    category = pred["category"]
    sub = pred["subcategory"]
    parents = data["parents"]
    emitted = sub >= 0
    bad_sub = emitted & (
        (category < 0) | (parents["subcategory"][np.maximum(sub, 0)] != category)
    )
    allowed = (parents["subject_tags"][None, :] < 0) | (
        parents["subject_tags"][None, :] == category[:, None]
    )
    bad_tags = pred["subject_tags"] & ~allowed
    return {
        "subcategory_emitted": int(emitted.sum()),
        "subcategory_invalid": int(bad_sub.sum()),
        "tag_emitted": int(pred["subject_tags"].sum()),
        "tag_invalid": int(bad_tags.sum()),
        "invalid_tag_probability_entries": int(
            np.sum((p["subject_tags"] > 0) & ~allowed)
        ),
        "invalid_subcategory_probability_entries": int(
            np.sum(
                (p["subcategory"] > 0)
                & ~(parents["subcategory"][None, :] == category[:, None])
            )
        ),
        "styles_over2": int(np.sum(pred["editorial_format"].sum(axis=1) > 2)),
        "invalid_single_probability_rows": int(
            sum(
                np.sum(~np.isclose(p[h].sum(axis=1), 1, atol=1e-7))
                for h in ("category", "subcategory", "intent")
            )
        ),
        "missing_category_outputs": int(np.sum(category < 0)),
        "missing_subcategory_outputs": int(np.sum(sub < 0)),
        "missing_intent_outputs": int(np.sum(pred["intent"] < 0)),
    }


def ranking(truth, prob, observed, candidates, ids):
    precision = {1: [], 3: []}
    recall = []
    lrap = []
    empty = 0
    no_rank = 0
    for y, p, m, rankmask in zip(truth, prob, observed, candidates, strict=True):
        positive = y & m
        count = int(positive.sum())
        eligible = np.flatnonzero(m & rankmask)
        if not count:
            empty += 1
        if not len(eligible):
            no_rank += 1
        ordered = sorted(eligible, key=lambda j: (-p[j], ids[j]))
        for k in (1, 3):
            chosen = ordered[:k]
            if chosen:
                precision[k].append(float(positive[chosen].sum() / len(chosen)))
        if count:
            recall.append(float(positive[ordered[:3]].sum() / count))
        if count:
            known = np.flatnonzero(m)
            values = []
            for j in np.flatnonzero(positive):
                ranked = known[p[known] >= p[j]]
                values.append(float(positive[ranked].sum() / len(ranked)))
            lrap.append(float(np.mean(values)))
    return {
        "precision_at1": float(np.mean(precision[1])) if precision[1] else None,
        "precision_at3": float(np.mean(precision[3])) if precision[3] else None,
        "recall_at3": float(np.mean(recall)) if recall else None,
        "lrap": float(np.mean(lrap)) if lrap else None,
        "ranking_counts": {
            "precision_at1_rows": len(precision[1]),
            "precision_at3_rows": len(precision[3]),
            "recall_at3_rows": len(recall),
            "lrap_rows": len(lrap),
            "true_empty_rows": empty,
            "no_eligible_rank_rows": no_rank,
        },
    }


def head_metrics(data, p, pred, contract, h, mask):
    labels = data["labels"][h]
    k = len(labels)
    n = int(mask.sum())
    multi = h in MULTI
    result = {
        "available": False,
        "reason": None,
        "n_eval": n,
        "n_creators": len(
            {r["creator_id"] for i, r in enumerate(data["rows"]) if mask[i]}
        ),
        "n_components": len(
            {r["identity_component_id"] for i, r in enumerate(data["rows"]) if mask[i]}
        ),
        "metrics": dict.fromkeys(SCALARS),
        "metric_reasons": {},
        "per_label": [],
        "supported_labels": [],
        "support10_labels": [],
        "confusion_counts": None,
        "confusion_row_normalized": None,
        "ranking_counts": None,
        "probability_rows_valid": 0,
        "uncalibrated_review_rate": None,
    }
    valid = (
        contract["available"][h]
        and n > 0
        and (h != "subcategory" or contract["available"]["category"])
    )
    y = data["y"][h][mask]
    pr = pred[h][mask]
    prob = p[h][mask]
    obs = data["mask"][h][mask]
    support = (
        (y.astype(bool) & obs).sum(axis=0) if multi else np.bincount(y, minlength=k)
    )
    for j, label in enumerate(labels):
        positive = (
            (data["y"][h][:, j] > 0) & mask & data["mask"][h][:, j]
            if multi
            else (data["y"][h] == j) & mask
        )
        result["per_label"].append(
            {
                "label": label,
                "precision": None,
                "recall": None,
                "f1": None,
                "support": int(support[j]),
                "creator_support": len(
                    {r["creator_id"] for i, r in enumerate(data["rows"]) if positive[i]}
                ),
                "component_support": len(
                    {
                        r["identity_component_id"]
                        for i, r in enumerate(data["rows"])
                        if positive[i]
                    }
                ),
                "n_observed": int(obs[:, j].sum()) if multi else n,
                "threshold": contract["thresholds"][h][j] if multi else None,
                "reason": None,
            }
        )
    if not valid:
        result["reason"] = (
            "unavailable_head_or_parent"
            if not contract["available"][h]
            or (h == "subcategory" and not contract["available"]["category"])
            else "no_eligible_rows"
        )
        result["metric_reasons"] = {name: result["reason"] for name in SCALARS}
        for row in result["per_label"]:
            row["reason"] = result["reason"]
        return result
    result["available"] = True
    if multi:
        truth = y > 0
        tp = (truth & pr & obs).sum(axis=0)
        fp = (~truth & pr & obs).sum(axis=0)
        fn = (truth & ~pr & obs).sum(axis=0)
    else:
        tp = np.array([np.sum((y == j) & (pr == j)) for j in range(k)])
        fp = np.array([np.sum((y != j) & (pr == j)) for j in range(k)])
        fn = support - tp
    precision = divide(tp, tp + fp)
    recall = divide(tp, tp + fn)
    f1 = divide(2 * tp, 2 * tp + fp + fn)
    for j, row in enumerate(result["per_label"]):
        observed = row["n_observed"] > 0
        row.update(
            precision=float(precision[j]) if observed else None,
            recall=float(recall[j]) if observed else None,
            f1=float(f1[j]) if observed else None,
            reason=None if observed else "no_observed_elements",
        )
    result["supported_labels"] = [labels[j] for j in range(k) if support[j] > 0]
    result["support10_labels"] = [labels[j] for j in range(k) if support[j] >= 10]
    metrics = result["metrics"]
    metrics.update(
        fixed_macro_f1=float(f1.mean()),
        supported_macro_f1=float(f1[support > 0].mean())
        if (support > 0).any()
        else None,
        support10_macro_f1=float(f1[support >= 10].mean())
        if (support >= 10).any()
        else None,
        weighted_f1=float(np.sum(f1 * support) / support.sum())
        if support.sum()
        else None,
        micro_f1=float(2 * tp.sum() / max((2 * tp + fp + fn).sum(), 1)),
    )
    if multi:
        tp_row = (truth & pr & obs).sum(axis=1)
        den_row = (truth & obs).sum(axis=1) + (pr & obs).sum(axis=1)
        sample = np.divide(
            2 * tp_row, den_row, out=np.ones(n, float), where=den_row > 0
        )
        metrics.update(
            samples_f1=float(sample.mean()),
            hamming_loss=float(((truth != pr) & obs).sum() / obs.sum())
            if obs.sum()
            else None,
            exact_match=float(np.all((truth == pr) | ~obs, axis=1).mean()),
            mean_predicted_labels=float((pr & obs).sum(axis=1).mean()),
            mean_true_labels=float((truth & obs).sum(axis=1).mean()),
            predicted_nonempty_share=float(((pr & obs).sum(axis=1) > 0).mean()),
            true_nonempty_share=float(((truth & obs).sum(axis=1) > 0).mean()),
        )
        candidates = np.ones_like(obs)
        if h == "subject_tags":
            parents = data["parents"][h]
            cats = pred["category"][mask]
            candidates = (parents[None, :] < 0) | (parents[None, :] == cats[:, None])
            invalid = pr & ~candidates
            count = int(pr.sum())
            metrics["out_of_category_rate"] = (
                float(invalid.sum() / count) if count else None
            )
        ranks = ranking(truth, prob, obs, candidates, labels)
        result["ranking_counts"] = ranks.pop("ranking_counts")
        metrics.update(ranks)
    else:
        confusion = np.zeros((k, k + 1), int)
        np.add.at(confusion, (y, np.where(pr >= 0, pr, k)), 1)
        result["confusion_counts"] = confusion.tolist()
        result["confusion_row_normalized"] = divide(
            confusion, support[:, None]
        ).tolist()
        metrics["accuracy"] = float(np.mean(y == pr))
        top = np.argsort(-prob, axis=1, kind="stable")[:, :3]
        metrics["top3_accuracy"] = float(
            np.mean([y[i] in top[i, prob[i, top[i]] > 0] for i in range(n)])
        )
        distributions = np.isclose(prob.sum(axis=1), 1, atol=1e-7) & np.isfinite(
            prob
        ).all(axis=1)
        result["probability_rows_valid"] = int(distributions.sum())
        if distributions.all():
            metrics["log_loss"] = float(
                -np.log(np.clip(prob[np.arange(n), y], 1e-15, 1)).mean()
            )
            confidence = prob.max(axis=1)
            correct = pr == y
            ece = 0.0
            for b in range(10):
                take = (confidence >= b / 10) & (
                    (confidence < (b + 1) / 10) if b < 9 else (confidence <= 1)
                )
                if take.any():
                    ece += take.mean() * abs(
                        correct[take].mean() - confidence[take].mean()
                    )
            metrics["ece10"] = float(ece)
        else:
            for name in ("log_loss", "ece10"):
                result["metric_reasons"][name] = (
                    "some eligible rows have no normalized distribution; no rows silently dropped"
                )
        if h == "subcategory":
            category = pred["category"][mask]
            true = data["y"]["category"][mask]
            right = category == true
            metrics["end_to_end_accuracy"] = float(np.mean(right & (pr == y)))
            metrics["conditional_accuracy"] = (
                float(np.mean(pr[right] == y[right])) if right.any() else None
            )
            emitted = pr >= 0
            metrics["structural_consistency"] = (
                float(np.mean(data["parents"][h][pr[emitted]] == category[emitted]))
                if emitted.any()
                else None
            )
    metrics["primary"] = (
        metrics["micro_f1"] if h == "subject_tags" else metrics["fixed_macro_f1"]
    )
    if h == "category":
        result["uncalibrated_review_rate"] = float((prob.max(axis=1) < 0.5).mean())
    for name, value in metrics.items():
        if value is None and name not in result["metric_reasons"]:
            result["metric_reasons"][name] = "not_applicable_or_no_eligible_denominator"
    return result


def compute_metrics(
    data, p, contract, *, population="all_eligible_reference", row_filter=None
):
    pred = predictions(p, contract["thresholds"], data["labels"])
    heads = {}
    for h in HEADS:
        mask = pop(data, h, population)
        if row_filter is not None:
            mask &= row_filter
        heads[h] = head_metrics(data, p, pred, contract, h, mask)
    values = [heads[h]["metrics"]["primary"] for h in HEADS]
    return {
        "schema_version": METRIC_CONTRACT["version"],
        "population": population,
        "heads": heads,
        "selection_score": float(np.mean(values))
        if all(v is not None for v in values)
        else None,
        "selection_score_reason": None
        if all(v is not None for v in values)
        else "missing_primary_output_or_population",
        "structural_audit": structure(data, p, pred),
        "review_threshold": 0.5,
        "review_calibrated": False,
    }


def breakdowns(data, p, contract, min_rows=30):
    result = []
    for axis in (
        "language",
        "original_hashtags_present",
        "word_bucket",
        "needs_review_uncalibrated",
    ):
        for value in sorted({str(r[axis]) for r in data["rows"]}):
            row_filter = np.array([str(r[axis]) == value for r in data["rows"]])
            for h in HEADS:
                mask = pop(data, h, "all_eligible_reference") & row_filter
                metrics = head_metrics(
                    data,
                    p,
                    predictions(p, contract["thresholds"], data["labels"]),
                    contract,
                    h,
                    mask,
                )
                result.append(
                    {
                        "axis": axis,
                        "value": value,
                        "head": h,
                        "n_eval": metrics["n_eval"],
                        "creators": metrics["n_creators"],
                        "components": metrics["n_components"],
                        "primary": metrics["metrics"]["primary"]
                        if metrics["n_eval"] >= min_rows
                        else None,
                        "reason": "n<30"
                        if metrics["n_eval"] < min_rows
                        else metrics["reason"],
                        "class_support": {
                            row["label"]: row["support"] for row in metrics["per_label"]
                        },
                    }
                )
    return result
