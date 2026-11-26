"""Per-label thresholds for tags / formats with 2-fold creator cross-fitting on validation.

Each validation post is scored with thresholds fitted on the OTHER fold's creators, so the
reported validation metric never uses a threshold fitted on the same posts (protocol §5).
`final` thresholds (fitted on all of validation) are stored for later phases. Candidates are the
label's own score quantiles, so any score scale works (probabilities or cosines).
"""

import hashlib

import numpy as np

QUANTILES = np.linspace(0.0, 1.0, 101)[1:-1]  # candidates from the label's own score distribution


def creator_fold(creator_pid: str, folds: int = 2) -> int:
    return int(hashlib.sha256(("crossfit:" + creator_pid).encode()).hexdigest(), 16) % folds


def _best(gold: np.ndarray, scores: np.ndarray, weights: np.ndarray) -> float:
    if not gold.any():
        return 0.5
    best, best_f1 = 0.5, -1.0
    for t in np.unique(np.quantile(scores, QUANTILES)):
        p = scores >= t
        tp = (weights * (p & gold)).sum()
        fp = (weights * (p & ~gold)).sum()
        fn = (weights * (~p & gold)).sum()
        f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
        if f1 > best_f1:
            best, best_f1 = float(t), f1
    return best


def fit(gold: np.ndarray, scores: np.ndarray, weights: np.ndarray) -> np.ndarray:
    return np.array([_best(gold[:, j], scores[:, j], weights) for j in range(gold.shape[1])])


def cross_fit(gold, scores, weights, creators) -> tuple[np.ndarray, dict]:
    """(per-post threshold matrix from the other fold, {"fold_0", "fold_1", "final"})."""
    folds = np.array([creator_fold(c) for c in creators])
    per_post = np.zeros_like(scores, dtype=float)
    fitted = {}
    for f in (0, 1):
        thr = fit(gold[folds == f], scores[folds == f], weights[folds == f])
        fitted[f"fold_{f}"] = thr
        per_post[folds != f] = thr
    fitted["final"] = fit(gold, scores, weights)
    return per_post, {k: v.tolist() for k, v in fitted.items()}
