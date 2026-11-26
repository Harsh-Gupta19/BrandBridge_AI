"""Calibration (Phase 5): temperature scaling per single-label head, 2-fold creator cross-fitting
on validation (fit on one half of the creators, apply to the other, swap), ECE with 15 bins and
reliability-diagram data. Stored scores are probabilities; logits are taken as log(p)."""

from typing import Any

import numpy as np
from scipy.optimize import minimize_scalar

from app.ml.training.content_understanding.experiments.metrics import ECE_BINS
from app.ml.training.content_understanding.experiments.thresholds import creator_fold

EPS = 1e-12
ECE_TARGET = 0.05


def apply_temperature(probs: np.ndarray, t: float) -> np.ndarray:
    """softmax(log p / T). Classes with probability 0 stay 0 (e.g. subcategories outside the
    predicted category after the parent-consistent step); an all-zero row stays all zero."""
    probs = np.asarray(probs, dtype=float)
    support = probs > 0
    with np.errstate(divide="ignore"):
        z = np.where(support, np.log(np.where(support, probs, 1.0)) / t, -np.inf)
    top = np.max(np.where(support, z, -np.inf), axis=1, keepdims=True)
    top[~np.isfinite(top)] = 0.0
    e = np.where(support, np.exp(z - top), 0.0)
    total = e.sum(1, keepdims=True)
    return np.divide(e, total, out=np.zeros_like(e), where=total > 0)


def nll(probs: np.ndarray, gold: np.ndarray, weights: np.ndarray) -> float:
    p = np.clip(probs[np.arange(len(gold)), gold], EPS, 1.0)
    return float(-(weights * np.log(p)).sum() / weights.sum())


def fit_temperature(probs: np.ndarray, gold: np.ndarray, weights: np.ndarray) -> float:
    """T minimising the weighted log-loss (searched on log T in [log 0.05, log 20])."""
    res = minimize_scalar(
        lambda lt: nll(apply_temperature(probs, float(np.exp(lt))), gold, weights),
        bounds=(np.log(0.05), np.log(20.0)),
        method="bounded",
        options={"xatol": 1e-4},
    )
    return float(np.exp(res.x))


def folds_of(creators) -> np.ndarray:
    return np.array([creator_fold(c) for c in creators])


def cross_fit_temperature(
    probs: np.ndarray, gold: np.ndarray, weights: np.ndarray, creators
) -> tuple[np.ndarray, dict[str, float]]:
    """Each post is calibrated with the temperature fitted on the other fold's creators."""
    folds = folds_of(creators)
    out = np.empty_like(probs, dtype=float)
    temps = {}
    for f in (0, 1):
        fit, apply = folds != f, folds == f
        t = fit_temperature(probs[fit], gold[fit], weights[fit])
        temps[f"fold_{f}"] = t  # applied to fold f, fitted on the other fold
        out[apply] = apply_temperature(probs[apply], t)
    temps["final"] = fit_temperature(probs, gold, weights)
    return out, temps


def reliability(
    probs: np.ndarray, gold: np.ndarray, weights: np.ndarray, bins: int = ECE_BINS
) -> dict[str, Any]:
    """Weighted ECE (top-label) with equal-width bins, and the per-bin diagram data."""
    conf = probs.max(1)
    correct = (probs.argmax(1) == gold).astype(float)
    b = np.minimum((conf * bins).astype(int), bins - 1)
    total = weights.sum()
    ece, rows = 0.0, []
    for k in range(bins):
        sel = b == k
        if not sel.any():
            continue
        w = weights[sel]
        acc = float((w * correct[sel]).sum() / w.sum())
        avg = float((w * conf[sel]).sum() / w.sum())
        ece += w.sum() / total * abs(acc - avg)
        rows.append({"bin": k, "share": float(w.sum() / total), "confidence": avg, "accuracy": acc})
    return {"ece": float(ece), "bins": rows}
