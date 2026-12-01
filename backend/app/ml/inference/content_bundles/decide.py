"""Decisions of bundles v1.1 (ported unchanged): temperature + τ abstain for single-label
dimensions, the D141 shrunk per-label thresholds (+ the label cap) for multi-label ones, and S2
for the category (the parent of C1's subcategory, D199/D200)."""

from __future__ import annotations

import numpy as np

S2_RULE = "S2_subcategory_first"
MAX_LABELS = {"editorial_format": 2}


def apply_temperature(probs: np.ndarray, t: float) -> np.ndarray:
    """softmax(log p / T); classes with probability 0 stay 0, an all-zero row stays zero."""
    probs = np.asarray(probs, dtype=float)
    support = probs > 0
    with np.errstate(divide="ignore"):
        z = np.where(support, np.log(np.where(support, probs, 1.0)) / t, -np.inf)
    top = np.max(np.where(support, z, -np.inf), axis=1, keepdims=True)
    top[~np.isfinite(top)] = 0.0
    e = np.where(support, np.exp(z - top), 0.0)
    total = e.sum(1, keepdims=True)
    return np.divide(e, total, out=np.zeros_like(e), where=total > 0)


def decide_single(probs: np.ndarray, decided: np.ndarray, temperature: float, tau: float) -> dict:
    cal = apply_temperature(probs, temperature)
    k = cal.argmax(1)
    rows = np.arange(len(cal))
    return {"index": k, "confidence": cal[rows, k], "abstain": cal[rows, k] < tau,
            "calibrated": cal, "decided_by": decided}


def decide_multi(scores: np.ndarray, rule: dict, dim: str) -> tuple[np.ndarray, np.ndarray]:
    """D141 'shrunk' / 'per_label': fixed per-label thresholds on the raw scores, then the cap."""
    if rule["rule"] not in ("shrunk", "per_label"):
        raise ValueError(f"decision rule {rule['rule']!r} is not supported in production")
    thr = np.broadcast_to(np.asarray(rule["fitted"]["thr"], float), scores.shape).copy()
    pred = scores >= thr
    k = MAX_LABELS.get(dim)
    if k:
        top = np.argsort(-scores, axis=1)[:, :k]
        keep = np.zeros_like(pred)
        np.put_along_axis(keep, top, True, axis=1)
        pred &= keep
    return pred, thr


def marginal(sub_probs: np.ndarray, parent: np.ndarray, n_categories: int) -> np.ndarray:
    out = np.zeros((len(sub_probs), n_categories))
    np.add.at(out.T, parent, np.asarray(sub_probs, dtype=float).T)
    return out


def decide_s2(sub_probs: np.ndarray, parent: np.ndarray, n_categories: int,
              temperature: float, tau: float) -> dict:
    """Category = the parent of the calibrated subcategory argmax; confidence = the calibrated
    subcategory mass over that parent's children; abstain below tau."""
    cal_sub = apply_temperature(sub_probs, temperature)
    k = parent[cal_sub.argmax(1)]
    cal = marginal(cal_sub, parent, n_categories)
    rows = np.arange(len(k))
    return {"index": k, "confidence": cal[rows, k], "abstain": cal[rows, k] < tau,
            "calibrated": cal, "decided_by": np.array(["MODEL"] * len(k), dtype=object)}
