"""Metrics per dimension × Instagram / YouTube / combined (pooled and platform mean).

All counts are weighted by the 1/n prose weights. Intervals: 95% bootstrap resampling creators
(1,000 for validation; 2,000 for the one-time test run). Per-creator TP / FP / FN counts are built
once; a resample is then one matrix product. Headline macro-F1 averages measurable labels only;
low-support labels are reported per label. For tags / formats a label absent from a labelled post
counts as a negative, so precision (and F1) is a lower bound (D74).
"""

from typing import Any

import numpy as np
import pandas as pd
import scipy.sparse as sp

from app.ml.training.content_understanding.experiments.labels import (
    MAX_LABELS,
    PRIMARY,
    DimSpec,
)

PLATFORMS = {"instagram": "INSTAGRAM", "youtube": "YOUTUBE"}
ECE_BINS = 15


def predict(spec: DimSpec, scores: np.ndarray, thresholds: np.ndarray | None = None) -> np.ndarray:
    """Single: label index. Multi: bool matrix (score >= threshold), at most MAX_LABELS[dim] kept."""
    if not spec.multi:
        pred = scores.argmax(1)
        pred[scores.max(1) <= 0] = -1  # no prediction (e.g. gated / abstained): counts as a miss
        return pred
    thr = (
        np.full(scores.shape, 0.5)
        if thresholds is None
        else np.broadcast_to(thresholds, scores.shape)
    )
    pred = scores >= thr
    k = MAX_LABELS.get(spec.name)
    if k:
        top = np.argsort(-scores, axis=1)[:, :k]
        keep = np.zeros_like(pred)
        np.put_along_axis(keep, top, True, axis=1)
        pred &= keep
    return pred


def _onehot(idx: np.ndarray, n: int) -> np.ndarray:
    out = np.zeros((len(idx), n), dtype=bool)
    ok = idx >= 0
    out[np.flatnonzero(ok), idx[ok]] = True
    return out


def creator_counts(spec, gold, pred, weights, creators, n_creators) -> np.ndarray:
    """(n_creators, L, 3) weighted TP / FP / FN."""
    L = len(spec.labels)
    g = gold if spec.multi else _onehot(gold, L)
    p = pred if spec.multi else _onehot(pred, L)
    w = weights[:, None]
    stacked = np.concatenate([w * (p & g), w * (p & ~g), w * (~p & g)], axis=1)
    A = sp.csr_matrix(
        (np.ones(len(creators)), (creators, np.arange(len(creators)))),
        shape=(n_creators, len(creators)),
    )
    return np.asarray(A @ stacked).reshape(n_creators, 3, L).transpose(0, 2, 1)


def f1_scores(counts: np.ndarray, measurable: np.ndarray) -> dict[str, np.ndarray]:
    """counts (..., L, 3) -> macro (measurable, with support), macro over all labels, micro."""
    tp, fp, fn = counts[..., 0], counts[..., 1], counts[..., 2]
    denom = 2 * tp + fp + fn
    f1 = np.divide(2 * tp, denom, out=np.zeros_like(tp), where=denom > 0)
    has = (tp + fn) > 0
    m = has & measurable
    macro = np.where(m.sum(-1) > 0, (f1 * m).sum(-1) / np.maximum(m.sum(-1), 1), np.nan)
    macro_all = np.where(has.sum(-1) > 0, (f1 * has).sum(-1) / np.maximum(has.sum(-1), 1), np.nan)
    TP, FP, FN = tp.sum(-1), fp.sum(-1), fn.sum(-1)
    micro = np.divide(2 * TP, 2 * TP + FP + FN, out=np.zeros_like(TP), where=(2 * TP + FP + FN) > 0)
    return {"macro_f1": macro, "macro_f1_all_labels": macro_all, "micro_f1": micro}


def _resample(n_creators: int, n_boot: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, n_creators, size=(n_boot, n_creators))
    mult = np.zeros((n_boot, n_creators))
    np.add.at(mult, (np.repeat(np.arange(n_boot), n_creators), draws.ravel()), 1)
    return mult


def _ci(values: np.ndarray) -> list[float]:
    v = values[~np.isnan(values)]
    return (
        [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]
        if len(v)
        else [np.nan, np.nan]
    )


def secondary(spec: DimSpec, gold, scores, pred, weights) -> dict[str, float]:
    w = weights / weights.sum()
    out: dict[str, float] = {}
    if not spec.multi:
        top3 = np.argsort(-scores, 1)[:, :3]
        out["top3_accuracy"] = float((w * (top3 == gold[:, None]).any(1)).sum())
        conf = scores.max(1)
        correct = (pred == gold).astype(float)
        bins = np.minimum((conf * ECE_BINS).astype(int), ECE_BINS - 1)
        ece = 0.0
        for b in range(ECE_BINS):
            sel = bins == b
            if sel.any():
                ece += w[sel].sum() * abs(
                    (w[sel] * correct[sel]).sum() / w[sel].sum()
                    - (w[sel] * conf[sel]).sum() / w[sel].sum()
                )
        out["ece"] = float(ece)
        labels = spec.index
        for name, key in (("hinglish", "hinglish_f1"), ("brand_sponsored", "sponsored")):
            if name in labels:
                i = labels[name]
                tp = (w * ((pred == i) & (gold == i))).sum()
                prec = tp / max((w * (pred == i)).sum(), 1e-12)
                rec = tp / max((w * (gold == i)).sum(), 1e-12)
                if key == "hinglish_f1":
                    out[key] = float(2 * prec * rec / max(prec + rec, 1e-12))
                else:
                    from sklearn.metrics import average_precision_score

                    out["sponsored_precision"], out["sponsored_recall"] = float(prec), float(rec)
                    out["sponsored_pr_auc"] = float(
                        average_precision_score(gold == i, scores[:, i], sample_weight=weights)
                    )
    else:
        k = 3 if spec.name == "subject_tags" else 2
        top = np.argsort(-scores, 1)[:, :k]
        hit = np.take_along_axis(gold, top, 1).sum(1)
        out[f"recall_at_{k}"] = float((w * hit / np.maximum(gold.sum(1), 1)).sum())
        from sklearn.metrics import average_precision_score

        aps = [
            average_precision_score(gold[:, j], scores[:, j], sample_weight=weights)
            for j in range(len(spec.labels))
            if spec.measurable[j] and gold[:, j].any()
        ]
        out["map"] = float(np.mean(aps)) if aps else float("nan")
    return out


def per_label(spec: DimSpec, counts: np.ndarray, gold) -> list[dict[str, Any]]:
    tot = counts.sum(0)
    rows = []
    support = gold.sum(0) if spec.multi else np.bincount(gold, minlength=len(spec.labels))
    for j, lab in enumerate(spec.labels):
        tp, fp, fn = tot[j]
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        rows.append(
            {
                "label": lab,
                "measurable": spec.measurable[j],
                "posts": int(support[j]),
                "precision": round(float(p), 4),
                "recall": round(float(r), 4),
                "f1": round(float(2 * p * r / (p + r)) if p + r else 0.0, 4),
            }
        )
    return rows


def evaluate(
    spec: DimSpec,
    frame: pd.DataFrame,
    scores: np.ndarray,
    thresholds: np.ndarray | None = None,
    *,
    n_boot: int = 1000,
    seed: int = 20261126,
    category_pred: np.ndarray | None = None,
) -> dict[str, Any]:
    """frame: the scored posts (mask already applied) with creator_pid, platform, sample_weight."""
    gold = spec.gold(frame)
    pred = predict(spec, scores, thresholds)
    weights = frame.sample_weight.to_numpy(dtype=float)
    codes, creators = np.unique(frame.creator_pid.to_numpy(), return_inverse=True)
    measurable = np.array(spec.measurable)
    mult = _resample(len(codes), n_boot, seed)
    result: dict[str, Any] = {
        "dimension": spec.name,
        "primary": PRIMARY[spec.name],
        "posts": len(frame),
        "creators": len(codes),
        "n_boot": n_boot,
        "subsets": {},
    }
    boot = {}
    for subset, plat in {"pooled": None, **PLATFORMS}.items():
        sel = np.ones(len(frame), bool) if plat is None else (frame.platform == plat).to_numpy()
        if not sel.any():
            continue
        counts = creator_counts(spec, gold[sel], pred[sel], weights[sel], creators[sel], len(codes))
        point = {k: float(v) for k, v in f1_scores(counts.sum(0), measurable).items()}
        flat = counts.reshape(len(codes), -1)
        bs = f1_scores((mult @ flat).reshape(n_boot, len(spec.labels), 3), measurable)
        boot[subset] = bs
        result["subsets"][subset] = {
            "posts": int(sel.sum()),
            **{k: {"value": point[k], "ci95": _ci(bs[k])} for k in point},
            "secondary": secondary(spec, gold[sel], scores[sel], pred[sel], weights[sel]),
        }
        if subset == "pooled":
            result["per_label"] = per_label(spec, counts, gold[sel])
    if "instagram" in boot and "youtube" in boot:
        pm = {k: (boot["instagram"][k] + boot["youtube"][k]) / 2 for k in boot["pooled"]}
        result["subsets"]["platform_mean"] = {
            k: {
                "value": (
                    result["subsets"]["instagram"][k]["value"]
                    + result["subsets"]["youtube"][k]["value"]
                )
                / 2,
                "ci95": _ci(pm[k]),
            }
            for k in pm
        }
    if category_pred is not None and spec.name == "subcategory":
        from app.ml.training.content_understanding.taxonomy import load_taxonomy

        parent = {
            t["id"]: t["parent_id"] for t in load_taxonomy()["terms"] if t["kind"] == "subcategory"
        }
        result["hierarchy_consistency"] = float(
            np.mean([parent[spec.labels[p]] == c for p, c in zip(pred, category_pred, strict=True)])
        )
    result["low_support_labels"] = [r for r in result.get("per_label", []) if not r["measurable"]]
    return result


def paired_difference(
    spec: DimSpec,
    frame: pd.DataFrame,
    scores_a,
    scores_b,
    thr_a=None,
    thr_b=None,
    *,
    metric: str | None = None,
    n_boot: int = 1000,
    seed: int = 20261126,
) -> dict[str, Any]:
    """a − b on the same posts and the same creator resamples; counts only if the CI excludes 0."""
    metric = metric or PRIMARY[spec.name]
    gold = spec.gold(frame)
    weights = frame.sample_weight.to_numpy(dtype=float)
    codes, creators = np.unique(frame.creator_pid.to_numpy(), return_inverse=True)
    mult = _resample(len(codes), n_boot, seed)
    measurable = np.array(spec.measurable)
    out = {}
    for subset, plat in {"pooled": None, **PLATFORMS}.items():
        sel = np.ones(len(frame), bool) if plat is None else (frame.platform == plat).to_numpy()
        vals = []
        for scores, thr in ((scores_a, thr_a), (scores_b, thr_b)):
            pred = predict(spec, scores, thr)
            c = creator_counts(spec, gold[sel], pred[sel], weights[sel], creators[sel], len(codes))
            vals.append(
                (
                    float(f1_scores(c.sum(0), measurable)[metric]),
                    f1_scores(
                        (mult @ c.reshape(len(codes), -1)).reshape(n_boot, len(spec.labels), 3),
                        measurable,
                    )[metric],
                )
            )
        diff = vals[0][1] - vals[1][1]
        ci = _ci(diff)
        out[subset] = {
            "diff": vals[0][0] - vals[1][0],
            "ci95": ci,
            "significant": bool(ci[0] > 0 or ci[1] < 0),
            "p_value": bootstrap_p(diff),
        }
    return {"metric": metric, "subsets": out}


def bootstrap_p(diffs: np.ndarray) -> float:
    """Two-sided bootstrap p-value of a paired difference: twice the smaller tail share at 0,
    with the +1 correction (never 0 with a finite number of resamples)."""
    d = np.asarray(diffs, dtype=float)
    d = d[~np.isnan(d)]
    if not len(d):
        return float("nan")
    lo, hi = (np.sum(d <= 0) + 1) / (len(d) + 1), (np.sum(d >= 0) + 1) / (len(d) + 1)
    return float(min(1.0, 2 * min(lo, hi)))


def holm(p: list[float]) -> list[float]:
    """Holm step-down adjusted p-values (family-wise error)."""
    p = np.asarray(p, dtype=float)
    order = np.argsort(p)
    m = len(p)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p[i]))
        adj[i] = running
    return adj.tolist()


def benjamini_hochberg(p: list[float]) -> list[float]:
    """Benjamini-Hochberg adjusted p-values (q-values; false discovery rate)."""
    p = np.asarray(p, dtype=float)
    m = len(p)
    order = np.argsort(p)
    adj = np.empty(m)
    running = 1.0
    for rank in range(m - 1, -1, -1):
        i = order[rank]
        running = min(running, p[i] * m / (rank + 1))
        adj[i] = running
    return adj.tolist()
