"""Refit the brand-side weights from the feature cache with the existing trainer's own functions.

As `matching_training.train_and_tune` does: training rows are the scored labelled pairs (excluded pairs
left out), built by `matching_training.rows_for` (feature values with the prior when missing, missing
indicators, y = rating >= 2, objective); weights come from `weights.learn_brand` (non-negative L2
logistic regression; per objective when every objective has >= 150 labels, else one pooled model with
objective interactions) for every L2 strength of `L2_GRID`; the strength with the best validation mutual
NDCG@5 on the tuning set (ties -> the stronger L2) is kept. Objectives without a fit keep the base weights;
the creator side keeps the base weights (E5b-brand style). The cached feature values do not depend on the
weights, so nothing is recomputed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment.features_cache import BRAND_FEATURES, CREATOR_FEATURES

PRIMARY = "ndcg_mutual"


@dataclass(frozen=True)
class Refit:
    """The chosen L2 strength, its weights, and the grid it was chosen from."""

    l2: float
    weights: sc.Weights
    mode: str
    grid: list[dict[str, Any]]
    n_rows: int
    positives: int


def trainer_rows(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating],
                 source: str) -> list[dict[str, Any]]:
    """The trainer's row format for the scored rows labelled by `source`."""
    out = []
    for r in rows:
        rating = ratings.get((r["campaign_id"], r["creator_pid"], source))
        if rating is None or not r["scored"] or source not in (r["label_sources"] or "").split(";"):
            continue
        out.append({"objective": r["objective"], "brand_rating": rating.brand, "creator_rating": rating.creator,
                    "brand": {f: (r[f"{f}__value"], r[f"{f}__missing"]) for f in BRAND_FEATURES},
                    "creator": {f: (r[f"{f}__value"], r[f"{f}__missing"]) for f in CREATOR_FEATURES}})
    return out


def with_brand(base: sc.Weights, learned: Mapping[str, Mapping[str, float]]) -> sc.Weights:
    """Base weights with the learned objectives' brand weights."""
    brand = {o: dict(w) for o, w in base.brand.items()}
    brand.update({o: dict(w) for o, w in learned.items()})
    return sc.Weights(brand, dict(base.creator))


def tuning_score(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating],
                 weights: sc.Weights, sources: Sequence[str], *, k: int, gate_threshold: float,
                 resamples: int) -> float | None:
    """Mean mutual NDCG@k on the tuning set (all creators) with these weights."""
    rescored = sc.rescore(rows, weights, gate_threshold=gate_threshold)
    per = mx.per_campaign(rescored, ratings, sources, "all", k)
    return mx.summarise(per, k, resamples)[PRIMARY]["mean"]


def refit_brand(train_rows: Sequence[Mapping[str, Any]], train_ratings: Mapping[tuple[str, str, str], mx.Rating],
                tune_rows: Sequence[Mapping[str, Any]], tune_ratings: Mapping[tuple[str, str, str], mx.Rating],
                base: sc.Weights, *, train_source: str, tune_sources: Sequence[str], k: int,
                gate_threshold: float, resamples: int) -> Refit:
    """Fit the brand side for every L2 of the trainer's grid; keep the best on the tuning set."""
    from app.core.matching.config import BRAND_COMPONENTS
    from app.ml.training.weights import learn_brand
    from app.services.matching_training import L2_GRID, rows_for

    rows = rows_for(trainer_rows(train_rows, train_ratings, train_source), "brand")
    trials = []
    for l2 in L2_GRID:
        side = learn_brand(rows, BRAND_COMPONENTS, l2)
        weights = with_brand(base, side.weights)
        score = tuning_score(tune_rows, tune_ratings, weights, tune_sources, k=k, gate_threshold=gate_threshold,
                             resamples=resamples)
        trials.append((l2, weights, side, score))
    l2, weights, side, _ = max(trials, key=lambda t: ((t[3] if t[3] is not None else -1.0), t[0]))
    grid = [{"l2": t[0], PRIMARY: t[3], "mode": t[2].mode, "kept_hand": t[2].kept_hand,
             "converged": all(f.converged for f in t[2].fits)} for t in trials]
    return Refit(l2, weights, side.mode, grid, len(rows), sum(r.y for r in rows))
