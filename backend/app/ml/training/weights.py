"""Learned feature weights for the pair engine (Phase 9): non-negative logistic regression.

Pure: rows of feature values in, weights out; never queries the database.

* Targets: y = 1[rating >= 2] for one side (brand or creator).
* Columns: each feature's value (0-1, the prior when missing) with a coefficient >= 0, and a
  ``missing_<feature>`` indicator per feature with a free coefficient (it absorbs the prior; it
  is not part of the weights). An intercept is free and not penalised.
* L2 on every coefficient but the intercept; the strength is chosen on VALIDATION by the caller.
* Weights: w = beta / sum(beta) over the feature columns of one objective (brand) or of the
  creator side. All-zero beta -> no weights (the caller keeps the hand weights and says so).
* Brand side with few labels: when an objective has fewer than ``min_per_objective`` labels,
  one pooled model is fitted with objective interactions for reach_fit and budget_fit only
  (one column per objective for each of the two; the other features are shared).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize

INTERACTED = ("reach_fit", "budget_fit")
MIN_PER_OBJECTIVE = 150
WEIGHT_DIGITS = 4


@dataclass(frozen=True)
class Row:
    """One labelled pair on one side."""

    values: Mapping[str, float]  # feature -> value used by the engine (prior when missing)
    missing: Mapping[str, bool]
    y: int  # 1[rating >= 2]
    objective: str = ""  # brand side only


@dataclass
class Fit:
    columns: list[str]
    coef: dict[str, float]
    intercept: float
    l2: float
    n: int
    positives: int
    log_loss: float
    converged: bool


@dataclass
class SideWeights:
    """Learned weights of one side: objective -> feature -> weight ('' = the creator side)."""

    weights: dict[str, dict[str, float]]
    fits: list[Fit]
    mode: str  # "per_objective" | "pooled_interactions" | "creator"
    kept_hand: list[str] = field(default_factory=list)  # objectives without a usable fit


def _loss_and_grad(theta: np.ndarray, x: np.ndarray, y: np.ndarray, l2: float):
    w, b = theta[:-1], theta[-1]
    z = x @ w + b
    p = 1.0 / (1.0 + np.exp(-z))
    eps = 1e-12
    n = len(y)
    loss = -np.mean(y * np.log(p + eps) + (1 - y) * np.log(1 - p + eps)) + 0.5 * l2 * (w @ w)
    r = (p - y) / n
    grad = np.concatenate([x.T @ r + l2 * w, [r.sum()]])
    return loss, grad


def fit_logistic(x: np.ndarray, y: np.ndarray, nonnegative: Sequence[bool], l2: float
                 ) -> tuple[np.ndarray, float, float, bool]:
    """L2 logistic regression with the marked coefficients bounded at >= 0 (L-BFGS-B, a
    projected quasi-Newton solver). Returns (coef, intercept, unpenalised log loss, converged)."""
    bounds = [(0.0, None) if nn else (None, None) for nn in nonnegative] + [(None, None)]
    theta0 = np.zeros(x.shape[1] + 1)
    result = minimize(_loss_and_grad, theta0, args=(x, y, l2), jac=True, method="L-BFGS-B",
                      bounds=bounds, options={"maxiter": 2000})
    coef, intercept = result.x[:-1], float(result.x[-1])
    loss = float(_loss_and_grad(result.x, x, y, 0.0)[0])
    return coef, intercept, loss, bool(result.success)


def _design(rows: Sequence[Row], features: Sequence[str], objectives: Sequence[str] | None
            ) -> tuple[np.ndarray, list[str], list[bool]]:
    """Columns: feature values (non-negative), per-objective reach / budget when ``objectives``
    is given (non-negative), then missing indicators and objective dummies (free)."""
    columns: list[str] = []
    nonneg: list[bool] = []
    shared = [f for f in features if not (objectives and f in INTERACTED)]
    columns += shared
    nonneg += [True] * len(shared)
    if objectives:
        for f in INTERACTED:
            for o in objectives:
                columns.append(f"{f}:{o}")
                nonneg.append(True)
    columns += [f"missing_{f}" for f in features]
    nonneg += [False] * len(features)
    if objectives and len(objectives) > 1:
        columns += [f"objective:{o}" for o in objectives[1:]]  # the first is the baseline
        nonneg += [False] * (len(objectives) - 1)
    x = np.zeros((len(rows), len(columns)))
    index = {c: i for i, c in enumerate(columns)}
    for r, row in enumerate(rows):
        for f in shared:
            x[r, index[f]] = row.values[f]
        if objectives:
            for f in INTERACTED:
                x[r, index[f"{f}:{row.objective}"]] = row.values[f]
            if f"objective:{row.objective}" in index:
                x[r, index[f"objective:{row.objective}"]] = 1.0
        for f in features:
            x[r, index[f"missing_{f}"]] = 1.0 if row.missing[f] else 0.0
    return x, columns, nonneg


def normalise(beta: Mapping[str, float], features: Sequence[str]) -> dict[str, float] | None:
    """w = beta / sum(beta), rounded to 4 digits and summing to exactly 1 (the rounding rest goes
    to the largest weight). None when every beta is 0."""
    total = math.fsum(max(0.0, beta.get(f, 0.0)) for f in features)
    if total <= 1e-12:
        return None
    w = {f: round(max(0.0, beta.get(f, 0.0)) / total, WEIGHT_DIGITS) for f in features}
    largest = max(w, key=lambda f: w[f])
    w[largest] = round(1.0 - math.fsum(v for f, v in w.items() if f != largest), WEIGHT_DIGITS)
    return w


def _fit(rows: Sequence[Row], features: Sequence[str], l2: float,
         objectives: Sequence[str] | None = None) -> Fit:
    x, columns, nonneg = _design(rows, features, objectives)
    y = np.array([row.y for row in rows], dtype=float)
    coef, intercept, loss, ok = fit_logistic(x, y, nonneg, l2)
    return Fit(columns=columns, coef={c: float(v) for c, v in zip(columns, coef, strict=True)},
               intercept=intercept, l2=l2, n=len(rows), positives=int(y.sum()), log_loss=loss,
               converged=ok)


def learn_brand(rows: Sequence[Row], features: Sequence[str], l2: float, *,
                min_per_objective: int = MIN_PER_OBJECTIVE) -> SideWeights:
    """Brand-side weights per objective seen in ``rows``. Objectives absent from the rows are
    not returned (the caller keeps their hand weights)."""
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.objective] = counts.get(row.objective, 0) + 1
    objectives = sorted(counts)
    weights: dict[str, dict[str, float]] = {}
    kept: list[str] = []
    fits: list[Fit] = []
    if objectives and all(counts[o] >= min_per_objective for o in objectives):
        for o in objectives:
            fit = _fit([r for r in rows if r.objective == o], features, l2)
            fits.append(fit)
            w = normalise(fit.coef, features)
            if w is None:
                kept.append(o)
            else:
                weights[o] = w
        return SideWeights(weights, fits, "per_objective", kept)
    fit = _fit(rows, features, l2, objectives)
    fits.append(fit)
    for o in objectives:
        beta = {f: fit.coef[f] for f in features if f not in INTERACTED}
        beta.update({f: fit.coef[f"{f}:{o}"] for f in INTERACTED})
        w = normalise(beta, features)
        if w is None:
            kept.append(o)
        else:
            weights[o] = w
    return SideWeights(weights, fits, "pooled_interactions", kept)


def learn_creator(rows: Sequence[Row], features: Sequence[str], l2: float) -> SideWeights:
    fit = _fit(rows, features, l2)
    w = normalise(fit.coef, features)
    return SideWeights({"": w} if w else {}, [fit], "creator", [] if w else [""])
