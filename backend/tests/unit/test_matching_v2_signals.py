"""Matching v2 P4: content signals S1-S10 (Gate 1 kept S1, S5, S6, S7, S8, S9, S10) and the V1 hand weights."""

import math

import numpy as np
import pytest

from app.ml.training.matching_v2 import signals as sg


def test_evidence_scaling():
    assert sg.evidence(0) == 0 and sg.evidence(5) == 0.5 and sg.evidence(30) == 1.0
    assert sg.shrink(1.0, 5) == pytest.approx(0.75)
    assert sg.shrink(0.0, 10) == 0.0


def test_share_signal_sums_wanted_shares_and_scales():
    profile = {"shares": {"a": 0.6, "b": 0.3, "c": 0.1}, "n": 20}
    assert sg.share_signal(profile, ["a", "b"]) == pytest.approx(0.9)
    assert sg.share_signal(profile, ["a", "a"]) == pytest.approx(0.6)  # repeats count once
    assert sg.share_signal({"shares": {"a": 1.0}, "n": 2}, ["a"]) == pytest.approx(0.2 * 1 + 0.8 * 0.5)
    assert sg.share_signal(profile, ["z"]) == pytest.approx(0.0)


@pytest.mark.parametrize("profile,wanted,min_posts", [
    (None, ["a"], 1), ({"shares": {"a": 1}, "n": 0}, ["a"], 1), ({"shares": {"a": 1}, "n": 5}, [], 1),
    ({"shares": {"a": 1}, "n": 2}, ["a"], 3)])
def test_share_signal_missing(profile, wanted, min_posts):
    assert sg.share_signal(profile, wanted, min_posts) is None


def test_relevant_engagement():
    posts = [("a", 0.1), ("a", 0.2), ("a", 0.3), ("b", 0.9), ("a", None)]
    assert sg.relevant_engagement(posts, ["a"]) == pytest.approx(0.2)
    assert sg.relevant_engagement(posts, ["b"]) is None  # < 3 posts
    assert sg.relevant_engagement(posts, []) is None
    assert sg.relevant_engagement([("a", float("nan"))] * 3, ["a"]) is None


def test_best_post_and_cluster_similarity():
    camp = np.array([1.0, 0.0])
    posts = np.array([[1, 0], [0, 1], [1, 1], [-1, 0]], dtype=float)
    expected = (1 + 0 + math.sqrt(0.5)) / 3
    assert sg.best_post_similarity(posts, camp) == pytest.approx(expected)
    assert sg.best_post_similarity(posts[:2], camp) is None
    assert sg.best_post_similarity(posts, None) is None
    assert sg.cluster_similarity(np.array([[0, 1], [1, 1]], dtype=float), camp) == pytest.approx(math.sqrt(0.5))
    assert sg.cluster_similarity(np.empty((0, 2)), camp) is None


def test_pool_percentiles():
    raw = {"a": 0.1, "b": 0.2, "c": 0.2, "d": 0.5, "e": 0.9, "f": None}
    pct = sg.pool_percentiles(raw)
    assert pct["a"] == 0.0 and pct["e"] == 1.0 and pct["f"] is None
    assert pct["b"] == pct["c"] == pytest.approx((1 + 0.5) / 4)
    assert sg.pool_percentiles({"a": 0.1, "b": 0.2, "c": 0.3, "d": 0.4}) == dict.fromkeys("abcd")


def test_missing_is_neutral():
    assert sg.value_or_neutral(None) == (0.5, True)
    assert sg.value_or_neutral(0.8) == (0.8, False)


def test_hand_weights_rescale_and_split():
    base = {"AWARENESS": {"content_fit": 0.05, "cluster_engagement": 0.0, "category_fit": 0.3, "budget_fit": 0.6,
                          "reach_fit": 0.05}}
    w = sg.hand_weights(base, ["S1", "S5"])["AWARENESS"]
    assert "content_fit" not in w and "cluster_engagement" not in w
    assert w["S1"] == w["S5"] == pytest.approx(0.175)
    assert math.fsum(w[k] for k in ("category_fit", "budget_fit", "reach_fit")) == pytest.approx(0.65)
    assert w["budget_fit"] / w["category_fit"] == pytest.approx(2.0)
    assert math.fsum(w.values()) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        sg.hand_weights({"X": {"content_fit": 1.0}}, ["S1"])


def _ctx():
    from collections import defaultdict
    vecs = np.eye(4)
    return {"fields": {"k1": {"subcategory": ["s"], "commercial_intent": ["brand_sponsored"], "language": ["english"]}},
            "profiles": defaultdict(dict, {(f"c{i}", "all", "subcategory"): {"shares": {"s": i / 10}, "n": 20}
                                           for i in range(6)}),
            "post_rates": {}, "vectors": vecs, "post_rows": {},
            "centres": {"v1": {f"c{i}": np.array([[1.0, i / 5, 0, 0]]) for i in range(6)}},
            "campaign_vectors": {"brief": {"k1": np.array([1.0, 0, 0, 0])}, "text": {}}}


def test_arm_signals_and_rescoring():
    from app.ml.training.matching_v2 import p4

    rows = [{"split": "validation", "campaign_id": "k1", "creator_pid": f"c{i}", "scored": True, "status": "ELIGIBLE",
             "objective": "AWARENESS"} for i in range(6)]
    rows.append({"split": "validation", "campaign_id": "k1", "creator_pid": "cx", "scored": False,
                 "status": "EXCLUDED", "objective": "AWARENESS"})
    sig = p4.arm_signals(rows, p4.ARMS["V1"], _ctx())
    assert ("validation", "k1", "cx") not in sig
    s1 = sig[("validation", "k1", "c3")]["S1"]
    assert s1 == (pytest.approx(0.3), False)
    assert sig[("validation", "k1", "c0")]["S9"][0] == 1.0  # highest cosine in the pool (c0 = [1,0,..])
    assert sig[("validation", "k1", "c5")]["S9"][0] == 0.0
    assert sig[("validation", "k1", "c1")]["S5"] == (0.5, True)  # no commercial profile
    assert "S7" not in sig[("validation", "k1", "c1")]  # dropped (N13)
    c_sig = p4.arm_signals(rows, p4.ARMS["C"], _ctx())  # no structured text: falls back to the brief vector
    assert c_sig[("validation", "k1", "c0")]["S9"] == sig[("validation", "k1", "c0")]["S9"]


def test_weights_doc_shapes():
    from app.ml.training.matching_v2 import p4

    selected = {"brand": {"AWARENESS": {"content_fit": 0.05, "cluster_engagement": 0.0, "category_fit": 0.29,
                                        "budget_fit": 0.57, "reach_fit": 0.0, "engagement": 0.09,
                                        "authenticity": 0.0}}, "creator": {"pay_fit": 1.0}}
    doc = p4.weights_doc(selected)
    five = doc["brand"]["five_signals"]["weights"]["AWARENESS"]
    six = doc["brand"]["six_signals"]["weights"]["AWARENESS"]
    assert five["S1"] == pytest.approx(0.07) and six["S8"] == pytest.approx(0.35 / 6)
    assert "S7" not in five and "S7" not in six
    assert math.fsum(five.values()) == pytest.approx(1.0) and math.fsum(six.values()) == pytest.approx(1.0)
