"""Combined-pipeline metrics; genuine classifier probabilities only for PR/ECE."""

from __future__ import annotations

from collections import defaultdict

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_recall_fscore_support,
)

from experiments.output_01.portable_v13.brandbridge_output01_v13.val_bootstrap import (
    group_draws,
    interval,
)
from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import (
    fingerprint,
)

from .config import CLASSES


def point(
    rows: list[dict], minimum_predictions: int = 10, minimum_groups: int = 3
) -> dict:
    y = np.array([CLASSES.index(r["true_commercial_intent"]) for r in rows])
    p = np.array([CLASSES.index(r["commercial_intent"]) for r in rows])
    n = len(y)
    accepted = np.array(
        [
            r["commercial_intent"] == CLASSES[0] and r["confidence_band"] == "high"
            for r in rows
        ],
        bool,
    )
    correct = int(np.sum((y == 0) & accepted))
    wrong = int(np.sum((y != 0) & accepted))
    total = int(accepted.sum())
    true_brand = int(np.sum(y == 0))
    creators = len({r["creator_id"] for r, a in zip(rows, accepted, strict=True) if a})
    groups = len(
        {r["identity_component_id"] for r, a in zip(rows, accepted, strict=True) if a}
    )
    primary = {
        "precision": correct / total if total else None,
        "reason": None if total else "zero_accepted_predictions",
        "correct": correct,
        "incorrect": wrong,
        "accepted": total,
        "creator_count": creators,
        "independent_group_count": groups,
        "recall": correct / true_brand if true_brand else None,
        "true_brand_support": true_brand,
        "coverage": total / n if n else None,
        "support_safeguard": total >= minimum_predictions and groups >= minimum_groups,
    }
    if not n:
        return {
            "n_eval": 0,
            "macro_f1": None,
            "accuracy": None,
            "reason": "no_confident_hand_reference_rows",
            "brand_high": primary,
            "per_class": [],
            "confusion": np.zeros((4, 4), int).tolist(),
        }
    precision, recall, f1, support = precision_recall_fscore_support(
        y, p, labels=range(4), zero_division=0
    )
    per_class = [
        {
            "class": name,
            "precision": float(precision[j]),
            "recall": float(recall[j]),
            "f1": float(f1[j]),
            "support": int(support[j]),
            "creator_support": len(
                {r["creator_id"] for r in rows if r["true_commercial_intent"] == name}
            ),
        }
        for j, name in enumerate(CLASSES)
    ]
    return {
        "n_eval": n,
        "macro_f1": float(
            f1_score(y, p, labels=range(4), average="macro", zero_division=0)
        ),
        "accuracy": float(accuracy_score(y, p)),
        "brand_high": primary,
        "per_class": per_class,
        "confusion": confusion_matrix(y, p, labels=range(4)).tolist(),
    }


def probabilities(rows: list[dict]) -> dict:
    routed = [r for r in rows if r["label_source"] == "MODEL" and r["ci_probs"]]
    result = {}
    y = np.array([CLASSES.index(r["true_commercial_intent"]) for r in routed])
    for j, name in enumerate(CLASSES):
        if not routed:
            result[name] = {
                "n_eval": 0,
                "average_precision": None,
                "ece10": None,
                "reason": "no_classifier_routed_reference_rows",
                "curve": [],
            }
            continue
        p = np.array([r["ci_probs"][name] for r in routed])
        truth = (y == j).astype(int)
        ece = 0.0
        for b in range(10):
            take = (p >= b / 10) & ((p < (b + 1) / 10) if b < 9 else (p <= 1))
            if take.any():
                ece += take.mean() * abs(truth[take].mean() - p[take].mean())
        if truth.sum():
            precision, recall, threshold = precision_recall_curve(truth, p)
            curve = [
                {
                    "precision": float(a),
                    "recall": float(b),
                    "threshold": float(threshold[k]) if k < len(threshold) else None,
                }
                for k, (a, b) in enumerate(zip(precision, recall, strict=True))
            ]
        else:
            curve = []
        result[name] = {
            "n_eval": len(routed),
            "positive_support": int(truth.sum()),
            "average_precision": float(average_precision_score(truth, p))
            if truth.sum()
            else None,
            "ece10": float(ece),
            "reason": None if truth.sum() else "no_positive_references",
            "curve": curve,
            "pr_auc_convention": "average_precision_step_integral",
        }
    return result


def bootstrap(rows: list[dict], config: dict) -> tuple[dict, dict]:
    indices, draws, metadata = group_draws(
        {"rows": rows},
        config["metrics"]["bootstrap_resamples"],
        config["seed"],
        config["metrics"]["bootstrap_group"],
    )
    if indices is None:
        raise ValueError("Independent group IDs required")
    g = draws.shape[1]
    cm = np.zeros((g, 4, 4))
    high_correct = np.zeros(g)
    high_total = np.zeros(g)
    true_support = np.zeros((g, 4))
    for row, i in zip(rows, indices, strict=True):
        y = CLASSES.index(row["true_commercial_intent"])
        p = CLASSES.index(row["commercial_intent"])
        cm[i, y, p] += 1
        true_support[i, y] += 1
        if p == 0 and row["confidence_band"] == "high":
            high_total[i] += 1
            high_correct[i] += y == 0
    sampled = np.einsum("bg,gij->bij", draws, cm)
    tp = np.diagonal(sampled, axis1=1, axis2=2)
    denom = sampled.sum(axis=1) + sampled.sum(axis=2)
    macro = np.divide(2 * tp, denom, out=np.zeros_like(tp), where=denom > 0).mean(
        axis=1
    )
    accepted = draws @ high_total
    primary = np.divide(
        draws @ high_correct,
        accepted,
        out=np.full(len(draws), np.nan),
        where=accepted > 0,
    )
    if g < 3:
        macro[:] = np.nan
    if int(np.sum(high_total > 0)) < 3:
        primary[:] = np.nan
    coverage = {
        "independent_groups": g,
        "absent_fixed_labels": [
            CLASSES[j] for j in range(4) if not true_support[:, j].sum()
        ],
        "labels_in_fewer_than2_groups": [
            CLASSES[j] for j in range(4) if 0 < (true_support[:, j] > 0).sum() < 2
        ],
    }
    return {
        "macro_f1": interval(macro, coverage),
        "brand_high_precision": interval(
            primary, dict(coverage, independent_groups=int(np.sum(high_total > 0)))
        ),
        "metadata": metadata,
    }, {
        "macro_f1": macro,
        "brand_high_precision": primary,
        "draws_sha256": metadata["draws_sha256"],
        "population_sha256": fingerprint(
            [(r["post_id"], r["true_commercial_intent"], r["split"]) for r in rows]
        ),
        "metric_policy_sha256": fingerprint(config["metrics"]),
    }


def evaluate(rows: list[dict], config: dict) -> tuple[dict, dict]:
    if any(
        r["true_commercial_intent"] is None
        or r["label_provenance"].get("source") != "hand_label_file"
        or r["label_provenance"].get("unsure")
        for r in rows
    ):
        raise ValueError("Evaluation permits confident hand references only")
    result = point(
        rows,
        config["thresholds"]["minimum_predictions"],
        config["thresholds"]["minimum_creators"],
    )
    result["reference"] = "confident hand-label file; independent review not assumed"
    result["probability_metrics"] = probabilities(rows)
    result["intervals"], reps = bootstrap(rows, config)
    result["review_rate"] = (
        sum(r["needs_review"] for r in rows) / len(rows) if rows else None
    )
    result["independently_reviewed_rows"] = sum(
        r["label_provenance"].get("independently_reviewed") is True for r in rows
    )
    rule = defaultdict(list)
    bands = defaultdict(list)
    breakdowns = defaultdict(list)
    for row in rows:
        for match in row["rule_matches"]:
            rule[match["name"]].append((row, match["class_id"]))
        bands[(row["commercial_intent"], row["confidence_band"])].append(row)
        breakdowns[("language", row["language_group"])].append(row)
        breakdowns[("has_hashtags", str(row["has_hashtags"]))].append(row)
        group = (
            row.get("label_provenance", {})
            .get("original_record", {})
            .get("relabel_group")
        )
        if group:
            breakdowns[("relabel_group", group)].append(row)
    result["rule_audit"] = [
        {
            "rule": name,
            "matched_posts": len({r["post_id"] for r, j in items}),
            "evidence_occurrences": len(items),
            "correct_evidence_class": sum(
                r["true_commercial_intent"] == CLASSES[j] for r, j in items
            ),
            "evidence_class_precision": sum(
                r["true_commercial_intent"] == CLASSES[j] for r, j in items
            )
            / len(items),
            "matched_post_precision": sum(
                r["true_commercial_intent"] == CLASSES[j]
                for r, j in {r["post_id"]: (r, j) for r, j in items}.values()
            )
            / len({r["post_id"] for r, _ in items}),
            "winning_posts": len(
                {r["post_id"] for r, _ in items if r["rule_name"] == name}
            ),
        }
        for name, items in sorted(rule.items())
    ]
    result["band_audit"] = [
        {
            "class": name,
            "band": band,
            "n": len(items),
            "share": len(items) / len(rows),
            "precision": sum(
                r["commercial_intent"] == r["true_commercial_intent"] for r in items
            )
            / len(items),
        }
        for (name, band), items in sorted(bands.items())
    ]
    result["breakdowns"] = [
        {
            "dimension": kind,
            "value": name,
            "support": len(items),
            "creator_count": len({r["creator_id"] for r in items}),
            "small_sample_warning": len(items)
            < config["metrics"]["minimum_breakdown_rows"],
            "metrics": point(items),
        }
        for (kind, name), items in sorted(breakdowns.items())
    ]
    return result, reps


def paired(a: dict, b: dict) -> dict:
    if any(
        a[k] != b[k]
        for k in ("draws_sha256", "population_sha256", "metric_policy_sha256")
    ):
        raise ValueError("Paired inference populations/groups not aligned")
    return {
        name: interval(a[name] - b[name])
        for name in ("macro_f1", "brand_high_precision")
    }
