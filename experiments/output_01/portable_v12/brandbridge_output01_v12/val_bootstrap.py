"""Fixed-label component/creator bootstrap sufficient statistics, paired draws."""

import numpy as np

from .head_hierarchy import predictions
from .schema import HEADS
from .val_io import fingerprint
from .val_metrics import pop


def group_draws(data, resamples=1000, seed=42, group_field="identity_component_id"):
    if group_field not in ("identity_component_id", "creator_id"):
        raise ValueError("grouping must be explicit creator/component")
    values = [r.get(group_field) for r in data["rows"]]
    if any(not v for v in values):
        return (
            None,
            None,
            {"reason": "missing_independent_group_ids", "group_field": group_field},
        )
    groups = sorted(set(values))
    lookup = {v: i for i, v in enumerate(groups)}
    indices = np.array([lookup[v] for v in values], dtype=np.int64)
    g = len(groups)
    rng = np.random.default_rng(seed)
    draws = (
        rng.multinomial(g, np.full(g, 1 / g), size=resamples)
        if g
        else np.zeros((resamples, 0), int)
    )
    return (
        indices,
        draws,
        {
            "group_field": group_field,
            "group_count": g,
            "group_order_sha256": fingerprint(groups),
            "draws_sha256": fingerprint(draws.tolist()),
            "resamples": resamples,
            "seed": seed,
        },
    )


def replicates(data, p, contract, indices, draws, population="all_eligible_reference"):
    predicted = predictions(p, contract["thresholds"], data["labels"])
    n_groups = draws.shape[1]
    result = {}
    coverage = {}
    for h in HEADS:
        mask = pop(data, h, population)
        n = int(mask.sum())
        k = len(data["labels"][h])
        rows = np.zeros(n_groups)
        np.add.at(rows, indices[mask], 1)
        tp = np.zeros((n_groups, k))
        fp = tp.copy()
        fn = tp.copy()
        support = tp.copy()
        if h in ("subject_tags", "editorial_format"):
            y = data["y"][h] > 0
            pr = predicted[h]
            observed = data["mask"][h] & mask[:, None]
            for j in range(k):
                np.add.at(
                    tp[:, j], indices, (y[:, j] & pr[:, j] & observed[:, j]).astype(int)
                )
                np.add.at(
                    fp[:, j],
                    indices,
                    (~y[:, j] & pr[:, j] & observed[:, j]).astype(int),
                )
                np.add.at(
                    fn[:, j],
                    indices,
                    (y[:, j] & ~pr[:, j] & observed[:, j]).astype(int),
                )
                np.add.at(
                    support[:, j], indices, (y[:, j] & observed[:, j]).astype(int)
                )
        else:
            y = data["y"][h]
            pr = predicted[h]
            for j in range(k):
                np.add.at(tp[:, j], indices, ((y == j) & (pr == j) & mask).astype(int))
                np.add.at(fp[:, j], indices, ((y != j) & (pr == j) & mask).astype(int))
                np.add.at(fn[:, j], indices, ((y == j) & (pr != j) & mask).astype(int))
                np.add.at(support[:, j], indices, ((y == j) & mask).astype(int))
        observed_groups = int(np.sum(rows > 0))
        positives = support.sum(axis=0)
        group_support = (support > 0).sum(axis=0)
        coverage[h] = {
            "n_eval": n,
            "independent_groups": observed_groups,
            "absent_fixed_labels": [
                data["labels"][h][j] for j in range(k) if positives[j] == 0
            ],
            "labels_in_fewer_than2_groups": [
                data["labels"][h][j]
                for j in range(k)
                if positives[j] > 0 and group_support[j] < 2
            ],
        }
        values = np.full(len(draws), np.nan)
        usable = (
            contract["available"][h]
            and n > 0
            and observed_groups >= 3
            and (h != "subcategory" or contract["available"]["category"])
        )
        if usable:
            a, b, c = draws @ tp, draws @ fp, draws @ fn
            den = 2 * a + b + c
            if h == "subject_tags":
                values = np.divide(
                    2 * a.sum(axis=1),
                    den.sum(axis=1),
                    out=np.zeros(len(draws)),
                    where=den.sum(axis=1) > 0,
                )
            else:
                values = np.divide(
                    2 * a, den, out=np.zeros_like(a), where=den > 0
                ).mean(axis=1)
            values[(draws @ rows) == 0] = np.nan
        result[h] = values
    stacked = np.stack([result[h] for h in HEADS])
    valid = np.isfinite(stacked).all(axis=0)
    combined = np.full(len(draws), np.nan)
    combined[valid] = stacked[:, valid].mean(axis=0)
    result["selection_score"] = combined
    return result, coverage


def interval(values, coverage=None):
    finite = values[np.isfinite(values)]
    caveats = []
    if coverage:
        if coverage["independent_groups"] < 20:
            caveats.append("fewer_than20_independent_groups")
        if coverage["absent_fixed_labels"]:
            caveats.append(
                "fixed_labels_absent_in_observed_population; interval conditional on observed validation coverage"
            )
        if coverage["labels_in_fewer_than2_groups"]:
            caveats.append("some_positive_labels_in_fewer_than2_groups")
    if len(finite) < max(30, 0.9 * len(values)):
        return {
            "lower": None,
            "upper": None,
            "reason": "too_few_groups_or_valid_resamples_or_unavailable_head",
            "valid_resamples": len(finite),
            "caveats": caveats,
        }
    low, high = np.percentile(finite, [2.5, 97.5])
    return {
        "lower": float(low),
        "upper": float(high),
        "reason": None,
        "valid_resamples": len(finite),
        "caveats": caveats,
    }


def bootstrap(
    data, p, contract, resamples=1000, seed=42, group_field="identity_component_id"
):
    indices, draws, info = group_draws(data, resamples, seed, group_field)
    if indices is None:
        arrays = {h: np.full(resamples, np.nan) for h in (*HEADS, "selection_score")}
        coverage = {}
    else:
        arrays, coverage = replicates(data, p, contract, indices, draws)
    results = {
        h: interval(arrays[h], coverage.get(h)) for h in (*HEADS, "selection_score")
    }
    if any(
        c["independent_groups"] < 20
        or c["absent_fixed_labels"]
        or c["labels_in_fewer_than2_groups"]
        for c in coverage.values()
    ):
        results["selection_score"]["caveats"].append(
            "combined_interval_inherits_head_coverage_limitations"
        )
    return {
        "design": info,
        "confidence": 0.95,
        "method": "percentile grouped resampling; fixed labels and fixed post-fit thresholds",
        "intervals": results,
        "coverage": coverage,
    }, arrays
