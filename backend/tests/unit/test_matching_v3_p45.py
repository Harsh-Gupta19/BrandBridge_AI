"""Matching v3 P4 + P5: metrics, paired comparisons, the selection rule, the gold re-ranking (synthetic data)."""

import pytest

from app.ml.training.matching_v3 import p45


def _r(cf, bo=3, ca=3):
    return {"content_fit": cf, "brand_overall": bo, "creator_accept": ca}


def test_question_metrics():
    m = p45.question_metrics([5, 1, 4, 4, 2, 3])
    assert m["p5"] == 0.6 and m["top3"] == pytest.approx(10 / 3) and m["best_rank"] == 1.0
    assert m["ndcg10"] < 1.0
    assert p45.question_metrics([5, 4, 4, 3, 2, 1])["ndcg10"] == pytest.approx(1.0)
    assert p45.question_metrics([1, 1, 1])["ndcg10"] is None  # no gain: undefined
    assert p45.question_metrics([2, 3, 5])["best_rank"] == 3.0


def test_per_campaign_orders_only_labelled_creators():
    labels = {("c1", "a"): _r(1), ("c1", "b"): _r(5)}
    per = p45.per_campaign({"c1": ["x", "b", "y", "a"], "c2": ["z"]}, labels)
    assert set(per) == {"c1"} and per["c1"]["content_fit"]["best_rank"] == 1.0


def _world(n=12, good="CF1"):
    """Campaigns where `good` puts the 5-rated creator first and B0 puts it last."""
    labels, orders = {}, {}
    for i in range(n):
        cid = f"c{i:02d}"
        pids = [f"{cid}p{j}" for j in range(6)]
        for j, p in enumerate(pids):
            labels[(cid, p)] = _r(5 if j == 0 else 1, 5 if j == 0 else 2, 5 if j == 0 else 2)
        orders[cid] = (pids, pids[::-1])
    per = {}
    for arm in p45.ARMS:
        for cond in p45.CONDITIONS:
            per[(arm, cond)] = p45.per_campaign({c: (o[0] if arm == good else o[1]) for c, o in orders.items()},
                                                labels)
    return per, sorted(orders)


def test_rules_pass_and_fail():
    per, cids = _world()
    sources = {"gold": cids[:6], "non_gold": cids[6:]}
    r = p45.arm_rules({"A": per, "B": per}, "CF1", sources)
    assert r["passed"] and r["judges"]["A"]["rule1"] and r["judges"]["A"]["rule3"]
    worse = p45.arm_rules({"A": per, "B": per}, "CF2", sources)  # same as B0: no gain
    assert not worse["judges"]["A"]["rule1"] and not worse["passed"]


def test_source_drop_fails_rule_3():
    per, cids = _world(good="B0")  # CF1 is worse than B0 everywhere
    r = p45.judge_rules(per, "CF1", {"gold": cids})
    assert r["rule3"] is False and r["per_source"]["gold:content_fit"]["significant_drop"]


def _rules(gains):
    out = {}
    for arm in p45.ARMS[1:]:
        ok = arm in gains
        out[arm] = {"passed": ok, "judges": {"A": {"gains": {"content_fit": {"mean": gains.get(arm)}}}}}
    return out


def test_select_largest_gain_and_tie_order():
    assert p45.select(_rules({}))["selected"] == "B0"
    assert p45.select(_rules({"CF1": 0.10, "HY": 0.05}))["selected"] == "CF1"
    assert p45.select(_rules({"CF1": 0.100, "CF2": 0.097}))["selected"] == "CF2"  # tie -> simpler
    assert p45.select(_rules({"HY": 0.100, "CF1": 0.096}))["selected"] == "CF1"
    assert p45.select(_rules({"CF1-FI": 0.5}))["selected"] == "B0"  # descriptive arms never selected


def test_gold_order_reproduces_and_moves():
    rows = [{"creator_pid": "a", "sb": 0.8, "sc": 0.8, "gate_pass": True},
            {"creator_pid": "b", "sb": 0.7, "sc": 0.8, "gate_pass": True},
            {"creator_pid": "c", "sb": 0.9, "sc": 0.4, "gate_pass": False}]
    ca = {"a": 0.5, "b": 0.5, "c": 0.5}
    assert p45.gold_order(rows, ca, ca, 0.65) == ["a", "b", "c"]
    assert p45.gold_order(rows, ca, {"a": 0.3, "b": 0.6}, 0.65) == ["b", "a", "c"]


def test_overlap_and_gain_of_gains():
    assert p45.overlap(list("abcdefghij"), list("abcdefghiz")) == {"shared": 9, "jaccard": 9 / 11}
    per, _ = _world()
    g = p45.gain_of_gains(per, "CF1", "B0", "content_fit")
    assert g["mean"] == 0.0
