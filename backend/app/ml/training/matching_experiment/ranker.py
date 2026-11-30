"""MQ7: pairwise LambdaMART on the cached features (XGBoost `XGBRanker`, objective `rank:ndcg`).

Training rows are the scored labelled pairs of the chosen sources (excluded pairs left out, as the
logistic-regression trainer does); the relevance label is the mutual rating (the lower side rating);
groups are campaign x label source, so no pair is compared across sources. Features: the 14 feature
values, their missing flags and objective indicators. A small fixed grid is searched and the setting with
the best mutual NDCG@5 on the tuning set kept (ties -> the simpler setting). Ranking keeps the harness's
rules: excluded pairs last, pairs below the creator gate (hand Sc) after the others, then the model score.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment.features_cache import FEATURES

OBJECTIVES = ("AWARENESS", "LAUNCH", "SALES", "CONTENT")
COLUMNS = (*(f"{f}__value" for f in FEATURES), *(f"{f}__missing" for f in FEATURES),
           *(f"objective:{o}" for o in OBJECTIVES))


@dataclass(frozen=True)
class Setting:
    """One grid point."""

    max_depth: int
    n_estimators: int
    learning_rate: float


@dataclass
class Fitted:
    """The chosen setting, its model and the grid it came from."""

    setting: Setting
    model: Any
    grid: list[dict[str, Any]]
    n_rows: int
    n_groups: int


def grid(config: Any) -> list[Setting]:
    """The grid in simplicity order (shallower, fewer trees, smaller steps first)."""
    return [Setting(d, n, lr) for d, n, lr in itertools.product(config.ranker_max_depth, config.ranker_n_estimators,
                                                                  config.ranker_learning_rate)]


def features(row: Mapping[str, Any]) -> list[float]:
    """The model's feature vector of one cache row."""
    values = [float(row[f"{f}__value"]) for f in FEATURES]
    missing = [1.0 if row[f"{f}__missing"] else 0.0 for f in FEATURES]
    return values + missing + [1.0 if row["objective"] == o else 0.0 for o in OBJECTIVES]


def training_set(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating],
                 sources: Sequence[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """(X, y, qid, groups) of the scored labelled rows, sorted by group (campaign, source); y = mutual rating."""
    items = []
    for r in rows:
        if not r["scored"]:
            continue
        for s in (r["label_sources"] or "").split(";"):
            rating = ratings.get((r["campaign_id"], r["creator_pid"], s))
            if s in sources and rating is not None:
                items.append(((r["campaign_id"], s), r["tie_order"], features(r), rating.mutual))
    items.sort(key=lambda it: (it[0], it[1]))
    groups = {g: i for i, g in enumerate(dict.fromkeys(it[0] for it in items))}
    x = np.array([it[2] for it in items], dtype=float)
    y = np.array([it[3] for it in items], dtype=float)
    qid = np.array([groups[it[0]] for it in items], dtype=int)
    return x, y, qid, len(groups)


class OpenMPConflictError(RuntimeError):
    """XGBoost would run in a process where torch's OpenMP runtime is already loaded."""


def check_openmp() -> None:
    """Refuse to fit when torch is loaded and OMP_NUM_THREADS is not 1: on macOS the two OpenMP runtimes
    crash (segfault) or deadlock in one process; one OpenMP thread, set before the process starts, avoids it."""
    import os
    import sys

    if "torch" in sys.modules and os.environ.get("OMP_NUM_THREADS") != "1":
        raise OpenMPConflictError("start the process with OMP_NUM_THREADS=1 to fit XGBoost next to torch")


def fit(x: np.ndarray, y: np.ndarray, qid: np.ndarray, setting: Setting, seed: int) -> Any:
    """A deterministic LambdaMART ranker (single thread, exact trees, fixed seed)."""
    check_openmp()
    from xgboost import XGBRanker

    model = XGBRanker(objective="rank:ndcg", max_depth=setting.max_depth, n_estimators=setting.n_estimators,
                      learning_rate=setting.learning_rate, tree_method="exact", n_jobs=1, random_state=seed,
                      subsample=1.0, colsample_bytree=1.0)
    model.fit(x, y, qid=qid)
    return model


def scored_rows(rows: Sequence[Mapping[str, Any]], model: Any) -> list[dict[str, Any]]:
    """Rows with `sr` replaced by the model's score (scored rows only; gate and exclusions unchanged)."""
    scored = [r for r in rows if r["scored"]]
    predictions = model.predict(np.array([features(r) for r in scored], dtype=float)) if scored else []
    lookup = {(r["campaign_id"], r["creator_pid"]): float(p) for r, p in zip(scored, predictions, strict=True)}
    return [dict(r, sr=lookup[(r["campaign_id"], r["creator_pid"])]) if r["scored"] else dict(r) for r in rows]


def tune(train_rows: Sequence[Mapping[str, Any]], train_ratings: Mapping[tuple[str, str, str], mx.Rating],
         tune_rows: Sequence[Mapping[str, Any]], tune_ratings: Mapping[tuple[str, str, str], mx.Rating], *,
         train_sources: Sequence[str], tune_sources: Sequence[str], config: Any, k: int, resamples: int) -> Fitted:
    """Fit every grid setting on the training sources; keep the best tuning mutual NDCG@k (ties -> simpler)."""
    x, y, qid, n_groups = training_set(train_rows, train_ratings, train_sources)
    trials = []
    for i, setting in enumerate(grid(config)):
        model = fit(x, y, qid, setting, config.ranker_seed)
        per = mx.per_campaign(scored_rows(tune_rows, model), tune_ratings, tune_sources, "all", k)
        score = mx.summarise(per, k, resamples)["ndcg_mutual"]["mean"]
        trials.append((i, setting, model, score))
    _, setting, model, _ = max(trials, key=lambda t: ((t[3] if t[3] is not None else -1.0), -t[0]))
    table = [{"max_depth": s.max_depth, "n_estimators": s.n_estimators, "learning_rate": s.learning_rate,
              "ndcg_mutual": score} for _, s, _, score in trials]
    return Fitted(setting, model, table, len(y), n_groups)


def importances(model: Any) -> dict[str, float]:
    """Gain importance per input column, normalised to sum to 1 (columns never split on get 0)."""
    raw = model.get_booster().get_score(importance_type="gain")
    gains = {name: float(raw.get(f"f{i}", 0.0)) for i, name in enumerate(COLUMNS)}
    total = sum(gains.values())
    return {name: round(v / total, 4) if total else 0.0 for name, v in sorted(gains.items(), key=lambda kv: -kv[1])}
