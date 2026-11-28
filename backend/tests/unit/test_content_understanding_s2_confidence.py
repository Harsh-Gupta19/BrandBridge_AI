"""D200: S2 category confidence on synthetic scores."""

import numpy as np

from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase10 import s2_confidence as S
from app.ml.training.content_understanding.experiments.phase10.consistency import Hierarchy

H = Hierarchy.from_labels(["a", "b"], ["a__x", "a__y", "b__z"])


def test_marginal_sums_children():
    m = S.marginal(np.array([[0.3, 0.2, 0.5]]), H)
    assert np.allclose(m, [[0.5, 0.5]])


def test_ece_matches_phase5_reliability_for_a_top_label():
    rng = np.random.default_rng(1)
    p = rng.dirichlet(np.ones(3), 400)
    gold = rng.integers(0, 3, 400)
    w = rng.uniform(0.5, 2, 400)
    ok = (p.argmax(1) == gold).astype(float)
    assert np.isclose(S.ece(p.max(1), ok, w), CAL.reliability(p, gold, w)["ece"])


def test_evaluate_on_synthetic_data():
    rng = np.random.default_rng(2)
    n = 300
    pc_cat = rng.dirichlet(np.ones(2), n)
    cond = np.column_stack([rng.uniform(0.1, 0.9, n), np.ones(n)])
    cond[:, 1] = 1 - cond[:, 0]
    pc_sub = np.column_stack([pc_cat[:, 0] * cond[:, 0], pc_cat[:, 0] * cond[:, 1], pc_cat[:, 1]])
    pa = rng.dirichlet(np.ones(2), n)
    gold_sub = pc_sub.argmax(1)
    gold_cat = H.parent[gold_sub]
    creators = np.array([f"c{i % 20}" for i in range(n)])
    out = S.evaluate(pa, pc_sub, pc_cat, H, gold_cat, gold_sub, np.ones(n), creators)
    assert out["c1_identity"]["max_abs_diff_marginal_vs_c1_category_head"] < 1e-12
    assert 0.8 <= out["S2"]["coverage"] <= 1.0 and 0.8 <= out["A_today"]["coverage"] <= 1.0
    assert out["S2"]["risk_covered"] < out["A_today"]["risk_covered"]  # gold follows C1 here
    assert np.isclose(out["A_today"]["ece"], out["A_today"]["ece_check_vs_phase5_reliability"])
