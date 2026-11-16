"""Sml, the structured score: the active model from the ladder (E1 rules -> E2 LR -> E3 RF ->
E4 XGBoost). Every ranker takes the feat-v1 dict and returns a probability-like score in
[0, 1] and a ``model_version`` that is pinned on the score row.

Until a trained artifact is registered in ``model_versions``, the ladder's first rung runs:
``RulesRanker`` (``rules-v1``), a transparent weighted sum of the fit features. It is the
baseline every trained model must beat in the report, not a placeholder to forget.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol

from app.ml.features.builder import FEATURE_NAMES, FEATURE_VERSION, feature_vector


class Ranker(Protocol):
    @property
    def model_version(self) -> str: ...

    @property
    def algorithm(self) -> str: ...

    def score(self, features: Mapping[str, float]) -> float: ...

    def score_many(self, rows: Sequence[Mapping[str, float]]) -> list[float]: ...


class RulesRanker:
    """E1: rules only. Weights sum to 1 over fit features already in [0, 1]."""

    model_version = "rules-v1"
    algorithm = "rules"
    feature_version = FEATURE_VERSION
    WEIGHTS: dict[str, float] = {
        "category_overlap": 0.22,
        "semantic_overall": 0.18,
        "format_coverage": 0.12,
        "platform_coverage": 0.08,
        "language_overlap": 0.10,
        "country_match": 0.06,
        "budget_headroom": 0.08,  # [-1, 1] -> folded to [0, 1] below
        "engagement_rate": 0.06,  # fraction; 8 % and above counts as 1
        "profile_completeness": 0.04,
        "verified_account": 0.03,
        "has_collab_history": 0.03,
    }

    def score(self, features: Mapping[str, float]) -> float:
        total = 0.0
        for name, weight in self.WEIGHTS.items():
            x = float(features.get(name, 0.0))
            if name == "budget_headroom":
                x = (x + 1.0) / 2.0
            elif name == "engagement_rate":
                x = min(1.0, x / 0.08)
            total += weight * max(0.0, min(1.0, x))
        return round(total, 5)

    def score_many(self, rows: Sequence[Mapping[str, float]]) -> list[float]:
        return [self.score(r) for r in rows]


class JoblibRanker:
    """E2+: a scikit-learn / XGBoost estimator saved with joblib, with predict_proba over
    FEATURE_NAMES. Loaded by ``load_ranker`` when model_versions has an active artifact."""

    def __init__(self, model_version: str, algorithm: str, estimator) -> None:
        self._version = model_version
        self._algorithm = algorithm
        self._estimator = estimator

    @property
    def model_version(self) -> str:
        return self._version

    @property
    def algorithm(self) -> str:
        return self._algorithm

    def score(self, features: Mapping[str, float]) -> float:
        return self.score_many([features])[0]

    def score_many(self, rows: Sequence[Mapping[str, float]]) -> list[float]:
        if not rows:
            return []
        matrix = [feature_vector(r) for r in rows]
        proba = self._estimator.predict_proba(matrix)
        return [round(float(p[-1]), 5) for p in proba]


def load_ranker(model_version: str | None, algorithm: str | None, artifact_path: str | None):
    """The active ranker: a joblib artifact when one is registered and readable, else rules."""
    if model_version and artifact_path and Path(artifact_path).exists():
        import joblib  # scikit-learn's dependency; present wherever a model was trained

        estimator = joblib.load(artifact_path)
        return JoblibRanker(model_version, algorithm or "unknown", estimator)
    return RulesRanker()


__all__ = ["FEATURE_NAMES", "JoblibRanker", "Ranker", "RulesRanker", "load_ranker"]
