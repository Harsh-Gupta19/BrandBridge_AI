"""Train the model ladder (Build Manual Part 10, E2 to E4) on feat-v1 pair rows.

    E1  rules        RulesRanker, no training (the baseline every model must beat)
    E2  logistic     LogisticRegression on standardised features, balanced classes
    E3  forest       RandomForestClassifier, balanced classes
    E4  xgboost      XGBClassifier, shallow trees

Every model is a scikit-learn estimator with ``predict_proba`` over FEATURE_NAMES (or a named
subset), so ``JoblibRanker`` serves any of them. Two feature sets are trained and reported:

    full          all 24 features
    rubric_blind  without the five features the weak-v1 rubric is built from
                  (category_overlap, category_accepted, platform_coverage, format_coverage,
                  language_overlap), so the model cannot simply re-learn the labelling rule

Layer rule: takes arrays and DataFrames; never queries the database or imports a service.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.features.builder import FEATURE_NAMES

RUBRIC_FEATURES: tuple[str, ...] = (
    "category_overlap",
    "category_accepted",
    "platform_coverage",
    "format_coverage",
    "language_overlap",
)
FEATURE_SETS: dict[str, tuple[str, ...]] = {
    "full": FEATURE_NAMES,
    "rubric_blind": tuple(f for f in FEATURE_NAMES if f not in RUBRIC_FEATURES),
}
LADDER: tuple[tuple[str, str], ...] = (
    ("E2", "logistic"),
    ("E3", "forest"),
    ("E4", "xgboost"),
)


@dataclass
class TrainedModel:
    rung: str
    algorithm: str
    feature_set: str
    feature_names: tuple[str, ...]
    estimator: Any
    train_rows: int
    positives: int

    def predict(self, matrix: np.ndarray) -> np.ndarray:
        return self.estimator.predict_proba(matrix)[:, -1]


class SubsetEstimator:
    """Wraps an estimator trained on a subset of FEATURE_NAMES so it still accepts the full
    24-column matrix ``JoblibRanker`` passes (the subset is picked here)."""

    def __init__(self, estimator: Any, feature_names: Sequence[str]) -> None:
        self.estimator = estimator
        self.feature_names = tuple(feature_names)
        self._index = [FEATURE_NAMES.index(f) for f in self.feature_names]

    def predict_proba(self, matrix) -> np.ndarray:
        arr = np.asarray(matrix, dtype=float)
        return self.estimator.predict_proba(arr[:, self._index])


def make_estimator(algorithm: str, *, seed: int = 7) -> Any:
    if algorithm == "logistic":
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler

        return make_pipeline(
            StandardScaler(),
            LogisticRegression(max_iter=2000, class_weight="balanced", C=1.0, random_state=seed),
        )
    if algorithm == "forest":
        from sklearn.ensemble import RandomForestClassifier

        return RandomForestClassifier(
            n_estimators=300,
            max_depth=8,
            min_samples_leaf=5,
            class_weight="balanced",
            n_jobs=-1,
            random_state=seed,
        )
    if algorithm == "xgboost":
        from xgboost import XGBClassifier

        return XGBClassifier(
            n_estimators=300,
            max_depth=4,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_lambda=1.0,
            eval_metric="logloss",
            n_jobs=4,
            random_state=seed,
        )
    raise ValueError(algorithm)


def train(
    rows: Sequence[dict[str, float]],
    labels: Sequence[int],
    *,
    rung: str,
    algorithm: str,
    feature_set: str = "full",
    seed: int = 7,
) -> TrainedModel:
    names = FEATURE_SETS[feature_set]
    X = np.asarray([[float(r[f]) for f in names] for r in rows], dtype=float)
    y = np.asarray(labels, dtype=int)
    if len(set(y.tolist())) < 2:
        raise ValueError("training labels need both classes")
    estimator = make_estimator(algorithm, seed=seed)
    if algorithm == "xgboost":
        positives = int(y.sum())
        negatives = int(len(y) - positives)
        estimator.set_params(scale_pos_weight=max(1.0, negatives / max(positives, 1)))
    estimator.fit(X, y)
    return TrainedModel(
        rung=rung,
        algorithm=algorithm,
        feature_set=feature_set,
        feature_names=names,
        estimator=SubsetEstimator(estimator, names),
        train_rows=int(len(y)),
        positives=int(y.sum()),
    )


def scores_for(model: TrainedModel, rows: Sequence[dict[str, float]]) -> list[float]:
    matrix = np.asarray([[float(r[f]) for f in FEATURE_NAMES] for r in rows], dtype=float)
    return [float(p) for p in model.estimator.predict_proba(matrix)[:, -1]]


def feature_importance(model: TrainedModel) -> dict[str, float]:
    """Importance per feature when the estimator exposes it (coefficients for logistic)."""
    est = model.estimator.estimator
    names = model.feature_names
    if hasattr(est, "feature_importances_"):
        values = est.feature_importances_
    elif hasattr(est, "named_steps"):
        last = list(est.named_steps.values())[-1]
        values = np.abs(getattr(last, "coef_", np.zeros((1, len(names))))[0])
    else:
        return {}
    total = float(np.sum(values)) or 1.0
    return {
        n: round(float(v) / total, 4)
        for n, v in sorted(zip(names, values, strict=True), key=lambda t: -t[1])
    }


def save(model: TrainedModel, path: Path) -> Path:
    import joblib

    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model.estimator, path)
    return path


def auc(labels: Sequence[int], scores: Sequence[float]) -> float | None:
    y = np.asarray(labels)
    if len(set(y.tolist())) < 2:
        return None
    from sklearn.metrics import roc_auc_score

    return float(roc_auc_score(y, np.asarray(scores)))
