"""Decision rules for the multi-label heads (D141)."""

import numpy as np
import pandas as pd
import pytest

from app.ml.training.content_understanding.experiments import decision_rules as DR
from app.ml.training.content_understanding.experiments.labels import spec


def test_topk_matrix_keeps_the_top_k_above_the_minimum():
    s = np.array([[0.9, 0.8, 0.3, 0.1], [0.4, 0.2, 0.1, 0.05]])
    pred = s >= DR.topk_matrix(s, 2, 0.35)
    assert pred.tolist() == [[True, True, False, False], [True, False, False, False]]


def test_shrinkage_moves_rare_labels_toward_the_global_threshold():
    per = np.array([0.99, 0.6])
    t = DR.shrink(per, 0.7, np.array([5, 5000]), kappa=50)
    assert t[0] == pytest.approx((5 / 55) * 0.99 + (50 / 55) * 0.7)
    assert abs(t[1] - 0.6) < 0.01


def test_platt_threshold_maps_back_to_raw_scores_exactly():
    rng = np.random.default_rng(0)
    scores = rng.uniform(0.01, 0.99, size=(500, 3))
    params = np.array([[2.0, -1.0], [0.5, 0.3], [1.0, 0.0]])
    fitted = {"params": params, "thr_global": 0.6}
    raw = DR.apply_rule("platt", fitted, scores)
    cal = DR.platt_apply(scores, params)
    assert (
        np.array_equal(scores >= raw, cal >= 0.6 - 1e-12)
        or ((scores >= raw) != (cal >= 0.6)).sum() <= 1
    )


def test_rules_cross_fit_on_a_small_multilabel_frame():
    s = spec("editorial_format")
    L = len(s.labels)
    rng = np.random.default_rng(1)
    n = 400
    gold = rng.random((n, L)) < 0.15
    gold[:, 0] = rng.random(n) < 0.5
    scores = np.clip(gold * 0.6 + rng.random((n, L)) * 0.5, 0, 1)
    frame = pd.DataFrame({
        "editorial_format": [list(np.array(s.labels)[g]) for g in gold],
        "editorial_format_state": "labeled",
        "sample_weight": 1.0,
        "creator_pid": [f"c{i % 40}" for i in range(n)],
        "platform": ["INSTAGRAM" if i % 2 else "YOUTUBE" for i in range(n)],
    })  # fmt: skip
    for rule in DR.RULES:
        thr, fitted = DR.cross_fit_rule(rule, s, frame, scores)
        assert thr.shape == scores.shape and set(fitted) == {
            "applied_to_fold_0",
            "applied_to_fold_1",
        }
    st = DR.stability(DR.cross_fit_rule("per_label", s, frame, scores)[1], s)
    assert 0 <= st["median_abs_diff"] <= 1


def test_threshold_profile_counts_decisions_by_threshold_band():
    s = spec("editorial_format")
    L = len(s.labels)
    frame = pd.DataFrame({
        "editorial_format": [[s.labels[0]], [s.labels[1]]],
        "editorial_format_state": "labeled",
        "sample_weight": 1.0,
        "creator_pid": ["a", "b"],
    })  # fmt: skip
    scores = np.zeros((2, L))
    scores[0, 0], scores[1, 2] = 0.25, 0.97
    thr = np.full((2, L), 0.5)
    thr[:, 0], thr[:, 2] = 0.2, 0.96
    out = DR.threshold_profile(s, frame, scores, thr)
    assert out["predictions"] == 2
    assert out["predictions_threshold_below_0_3"] == {
        "count": 1,
        "share_of_predictions": 0.5,
        "precision": 1.0,
    }
    assert out["predictions_threshold_above_0_95"]["count"] == 1
    assert out["predictions_threshold_above_0_95"]["precision"] == 0.0
