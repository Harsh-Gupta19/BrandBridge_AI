"""Fixed-denominator metrics and paired identity-group resampling."""

from __future__ import annotations

from itertools import combinations

import numpy as np
import pandas as pd

from app.ml.evaluation.category_classification import evaluate

EXCLUDED = "__excluded_prediction__"


def score(rows, predictions, scenario):
    labels = scenario["definition"]["evaluation_labels"]
    mapping = scenario["definition"]["mapping"]
    selected = [
        (r, p)
        for r, p in zip(rows, predictions, strict=True)
        if mapping[r["primary_category_original_23"]] is not None
    ]
    if not selected:
        return (
            {"available": False, "posts": 0, "reason": "No retained true-label population"},
            [],
            [],
        )
    truth = [mapping[r["primary_category_original_23"]] for r, p in selected]
    predicted = [mapping[p] if mapping[p] is not None else EXCLUDED for r, p in selected]
    frame = pd.DataFrame({"category": truth, "creator_id": [r["creator_id"] for r, p in selected]})
    metrics, per, _ = evaluate(frame, predicted, labels)
    metrics.pop("evaluation_split", None)
    metrics.update(
        available=True,
        independent_groups=len({r["group_id"] for r, p in selected}),
        correct=sum(a == b for a, b in zip(truth, predicted, strict=True)),
        errors=sum(a != b for a, b in zip(truth, predicted, strict=True)),
        supported_macro_f1=float(per.loc[per.supported, "f1"].mean()),
        unsupported_labels=int((~per.supported).sum()),
        supported_labels=int(per.supported.sum()),
    )
    columns = labels + ([EXCLUDED] if any(v is None for v in mapping.values()) else [])
    matrix = [
        [
            sum(t == actual and p == guess for t, p in zip(truth, predicted, strict=True))
            for guess in columns
        ]
        for actual in labels
    ]
    per = per.to_dict("records")
    for record in per:
        label = record["category"]
        record["false_positives"] = sum(
            p == label and t != label for t, p in zip(truth, predicted, strict=True)
        )
        record["false_negatives"] = sum(
            t == label and p != label for t, p in zip(truth, predicted, strict=True)
        )
    if sum(map(sum, matrix)) != len(selected):
        raise ValueError("Confusion population counts do not reconcile")
    return metrics, per, {"rows": labels, "columns": columns, "counts": matrix}


def paired_bootstrap(rows, by_candidate, scenario, settings):
    keep = [
        i
        for i, r in enumerate(rows)
        if scenario["definition"]["mapping"][r["primary_category_original_23"]] is not None
    ]
    rows = [rows[i] for i in keep]
    by_candidate = {key: [values[i] for i in keep] for key, values in by_candidate.items()}
    groups = sorted({r["group_id"] for r in rows})
    if len(groups) < settings["minimum_groups"]:
        return {
            "available": False,
            "groups": len(groups),
            "reason": "Fewer independent groups than the predeclared minimum; no interval claimed",
        }
    indexes = {g: [i for i, r in enumerate(rows) if r["group_id"] == g] for g in groups}
    rng = np.random.default_rng(settings["seed"])
    keys = list(by_candidate)
    samples = {k: [] for k in keys}
    for _ in range(settings["repetitions"]):
        draw = rng.choice(groups, size=len(groups), replace=True)
        ids = [i for g in draw for i in indexes[g]]
        population = [rows[i] for i in ids]
        # The same sampled identity groups and fixed label convention are used for every candidate.
        for key in keys:
            metric = score(population, [by_candidate[key][i] for i in ids], scenario)[0]
            samples[key].append(metric.get("macro_f1", float("nan")))
    alpha = (1 - settings["confidence"]) / 2

    def interval(values):
        a = np.asarray(values, dtype=float)
        a = a[np.isfinite(a)]
        return (
            {
                "low": float(np.quantile(a, alpha)),
                "high": float(np.quantile(a, 1 - alpha)),
                "valid_repetitions": len(a),
            }
            if len(a)
            else None
        )

    return {
        "available": True,
        "settings": settings,
        "groups": len(groups),
        "method": "Paired identity-group percentile bootstrap; no universal significance claim",
        "metric": "fixed_label_macro_f1",
        "candidate_intervals": {k: interval(v) for k, v in samples.items()},
        "paired_differences": {
            a + "__minus__" + b: interval(np.asarray(samples[a]) - np.asarray(samples[b]))
            for a, b in combinations(keys, 2)
        },
    }
