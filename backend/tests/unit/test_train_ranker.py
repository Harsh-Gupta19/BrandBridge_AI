"""The training ladder on a tiny synthetic feat-v1 set (pure, no database)."""

from __future__ import annotations

import random

import pytest

from app.ml.features.builder import FEATURE_NAMES
from app.ml.inference.ranker import JoblibRanker
from app.ml.training import train_ranker


def _rows(n: int = 120, seed: int = 3):
    rng = random.Random(seed)
    rows, labels = [], []
    for _ in range(n):
        f = {name: rng.random() for name in FEATURE_NAMES}
        f["metric_age_days"] = rng.random() * 100
        f["log_followers"] = rng.random() * 14
        # relevance follows semantic and category overlap, with noise
        score = 0.6 * f["semantic_overall"] + 0.4 * f["category_overlap"] + rng.gauss(0, 0.1)
        rows.append(f)
        labels.append(1 if score > 0.5 else 0)
    return rows, labels


def test_feature_sets_and_ladder() -> None:
    assert train_ranker.FEATURE_SETS["full"] == FEATURE_NAMES
    blind = train_ranker.FEATURE_SETS["rubric_blind"]
    assert "category_overlap" not in blind and "semantic_overall" in blind
    assert [r for r, _ in train_ranker.LADDER] == ["E2", "E3", "E4"]


@pytest.mark.parametrize("algorithm", ["logistic", "forest", "xgboost"])
def test_each_rung_trains_predicts_and_round_trips(tmp_path, algorithm) -> None:
    rows, labels = _rows()
    model = train_ranker.train(rows, labels, rung="Ex", algorithm=algorithm, feature_set="full")
    scores = train_ranker.scores_for(model, rows)
    assert len(scores) == len(rows) and all(0.0 <= s <= 1.0 for s in scores)
    assert train_ranker.auc(labels, scores) > 0.7
    importance = train_ranker.feature_importance(model)
    assert importance and abs(sum(importance.values()) - 1.0) < 0.01
    path = train_ranker.save(model, tmp_path / "m.joblib")
    import joblib

    served = JoblibRanker("test-1", algorithm, joblib.load(path))
    assert served.score(rows[0]) == pytest.approx(scores[0], abs=1e-5)  # the ranker rounds to 5 dp


def test_rubric_blind_subset_still_accepts_the_full_matrix() -> None:
    rows, labels = _rows()
    model = train_ranker.train(
        rows, labels, rung="E2", algorithm="logistic", feature_set="rubric_blind"
    )
    assert len(model.feature_names) == len(FEATURE_NAMES) - len(train_ranker.RUBRIC_FEATURES)
    assert len(train_ranker.scores_for(model, rows[:3])) == 3


def test_single_class_labels_are_refused() -> None:
    rows, _ = _rows(20)
    with pytest.raises(ValueError):
        train_ranker.train(rows, [1] * 20, rung="E2", algorithm="logistic")
