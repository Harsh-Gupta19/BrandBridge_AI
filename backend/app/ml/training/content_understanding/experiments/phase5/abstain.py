"""Abstain (Phase 5): a single-label head abstains ("needs review") when its calibrated top
probability is below tau. tau is cross-fitted by creator: the post's fold uses the tau fitted on the
other fold as the weighted quantile giving the target coverage (~90%). Risk-coverage curves rank
posts by confidence; risk = weighted error among the covered posts."""

from typing import Any

import numpy as np

from app.ml.training.content_understanding.experiments.phase5.calibrate import folds_of

TARGET_COVERAGE = 0.90


def weighted_quantile(x: np.ndarray, w: np.ndarray, q: float) -> float:
    order = np.argsort(x, kind="stable")
    cw = np.cumsum(w[order]) / w.sum()
    return float(x[order][min(np.searchsorted(cw, q), len(x) - 1)])


def cross_fit_tau(
    conf: np.ndarray, weights: np.ndarray, creators, coverage: float = TARGET_COVERAGE
) -> tuple[np.ndarray, dict[str, float]]:
    """Per-post tau from the other fold; abstain when conf < tau."""
    folds = folds_of(creators)
    tau = np.empty(len(conf))
    fitted = {}
    for f in (0, 1):
        fit = folds != f
        t = weighted_quantile(conf[fit], weights[fit], 1 - coverage)
        fitted[f"fold_{f}"] = t
        tau[folds == f] = t
    fitted["final"] = weighted_quantile(conf, weights, 1 - coverage)
    return tau, fitted


def risk_coverage(
    conf: np.ndarray, correct: np.ndarray, weights: np.ndarray, points: int = 50
) -> dict[str, Any]:
    """Curve of (coverage, risk) keeping the most confident posts first, and its area (AURC)."""
    order = np.argsort(-conf, kind="stable")
    w, c = weights[order], correct[order].astype(float)
    cov = np.cumsum(w) / w.sum()
    risk = np.cumsum(w * (1 - c)) / np.cumsum(w)
    aurc = float(np.sum(risk * np.diff(np.concatenate([[0.0], cov]))))
    idx = np.unique(np.linspace(0, len(cov) - 1, points).astype(int))
    return {
        "aurc": aurc,
        "curve": [{"coverage": float(cov[i]), "risk": float(risk[i])} for i in idx],
    }


def at_tau(conf, correct, weights, tau) -> dict[str, Any]:
    keep = conf >= tau
    w = weights
    cov = float(w[keep].sum() / w.sum())
    err_all = float((w * (1 - correct)).sum() / w.sum())
    err_kept = float((w[keep] * (1 - correct[keep])).sum() / max(w[keep].sum(), 1e-12))
    return {"coverage": cov, "risk_all": err_all, "risk_covered": err_kept, "abstain": ~keep}
