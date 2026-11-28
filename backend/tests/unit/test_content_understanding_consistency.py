"""D198 consistency strategies and the decision rule, on synthetic scores."""

import numpy as np

from app.ml.training.content_understanding.experiments.phase10 import consistency as C

H = C.Hierarchy.from_labels(["a", "b"], ["a__x", "a__y", "b__z"])


def _frame(gold_cat, gold_sub, creators=None):
    n = len(gold_cat)
    creators = np.zeros(n, int) if creators is None else np.asarray(creators)
    return C.Frame(np.asarray(gold_cat), np.asarray(gold_sub), np.ones(n), creators,
                   int(creators.max()) + 1, np.ones(2, bool), np.ones(3, bool))


# A says "a" (0.6); C1 says "b__z" (0.5) but its "a" children hold 0.5 together.
PA = np.array([[0.6, 0.4]])
PC = np.array([[0.3, 0.2, 0.5]])


def test_today_can_be_inconsistent():
    cat, sub = C.today(PA, PC, H)
    assert (cat[0], sub[0]) == (0, 2) and H.parent[sub[0]] != cat[0]


def test_s1_takes_the_best_child_of_the_category():
    cat, sub = C.s1_category_first(PA, PC, H)
    assert (cat[0], sub[0]) == (0, 0)


def test_s2_takes_the_parent_of_the_subcategory():
    cat, sub = C.s2_subcategory_first(PA, PC, H)
    assert (cat[0], sub[0]) == (1, 2)


def test_s3_joint_uses_conditional_subcategory_probabilities():
    # p(b) = 0.4 and p(z | b) = 1  vs  p(a) = 0.6 and p(x | a) = 0.6
    s = C.joint_scores(PA, PC, H, 1.0)
    assert np.isclose(s[0, 2], np.log(0.4)) and np.isclose(s[0, 0], np.log(0.6 * 0.6))
    assert C.s3_joint(PA, PC, H, 1.0)[1][0] == 2  # 0.4 > 0.36
    assert C.s3_joint(PA, PC, H, 2.0)[1][0] == 2
    assert C.s3_joint(PA, PC, H, 0.5)[1][0] == 0  # 0.6 * 0.6**0.5 = 0.46 > 0.4


def test_s4_withholds_only_inconsistent_subcategories():
    pa = np.vstack([PA, [[0.9, 0.1]]])
    pc = np.vstack([PC, [[0.7, 0.2, 0.1]]])
    cat, sub = C.s4_withhold(pa, pc, H)
    assert sub.tolist() == [C.WITHHELD, 0] and cat.tolist() == [0, 0]


def test_withheld_counts_as_a_miss_and_as_consistent():
    fr = _frame([0, 0], [0, 0])
    st = C.per_creator(np.array([0, 0]), np.array([C.WITHHELD, 0]), H, fr)
    s = C.scores(st, fr)
    assert s["joint_accuracy"] == 0.5 and s["consistency_rate"] == 1.0
    assert st["sub"].sum(0)[0].tolist() == [1, 0, 1]  # TP 1, FP 0, FN 1 for a__x


def test_decision_prefers_the_simpler_strategy_on_a_tie():
    same = {m: np.zeros(50) for m in ("category_macro_f1", "subcategory_macro_f1",
                                      "joint_accuracy", "consistency_rate")}
    boot = {k: same for k in ("today", "S1", "S2", "S3", "S4")}
    point = {k: {m: 0.5 for m in same} for k in boot}
    point["S2"]["subcategory_macro_f1"] = 0.51  # better point value, but not significant
    d = C.decide(point, boot)
    assert d["winner"] == "S1" and d["leaders"]["subcategory_macro_f1"] == "S2"


def test_decision_drops_a_strategy_that_lowers_category_f1():
    base = {m: np.full(50, 0.5) for m in ("category_macro_f1", "subcategory_macro_f1",
                                          "joint_accuracy", "consistency_rate")}
    worse = {**base, "category_macro_f1": np.full(50, 0.4)}
    boot = {"today": base, "S1": worse, "S2": base, "S3": base, "S4": base}
    point = {k: {m: float(v[m][0]) for m in v} for k, v in boot.items()}
    d = C.decide(point, boot)
    assert "S1" not in d["eligible"] and d["winner"] == "S4"


def test_compare_runs_end_to_end_on_synthetic_data():
    rng = np.random.default_rng(0)
    n = 60
    pa = rng.dirichlet(np.ones(2), n)
    pc = rng.dirichlet(np.ones(3), n)
    creators = np.arange(n) % 6
    fr = _frame(pa.argmax(1), pc.argmax(1), creators)
    out = C.compare(pa, pc, H, fr, creators % 2, n_boot=50)
    assert set(out["strategies"]) == {"today", "S1", "S2", "S3", "S4"}
    for k in ("S1", "S2", "S3"):
        assert out["strategies"][k]["consistency_rate"] == 1.0
    assert out["decision"]["winner"] in C.ORDER + ("today",)
