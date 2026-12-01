"""Matching v2 P5: v2 sources in the v1 rule, labels, rescoring, separation, specialist slice."""

import pytest

from app.ml.training.matching_v2 import p5


def _summary(v4, v5, pool, comb=0.5):
    return {s: {"ndcg_mutual": {"mean": x}} for s, x in (("v4", v4), ("v5", v5), ("pool", pool), ("combined", comb))}


def _diff(low, side_high=0.1):
    d = {"ndcg_mutual": {"ci95": [low, low + 0.1]}, "ndcg_brand": {"ci95": [-0.1, side_high]},
         "ndcg_creator": {"ci95": [-0.1, 0.1]}}
    return {"combined": d, "stratified": d}


def test_rule_needs_every_source_including_pool():
    a = _summary(0.5, 0.5, 0.5)
    assert p5.decide(_diff(0.01), a, _summary(0.6, 0.6, 0.6))["adopt"] is True
    assert p5.decide(_diff(0.01), a, _summary(0.6, 0.6, 0.49))["adopt"] is False  # lower on the pool
    assert p5.decide(_diff(-0.01), a, _summary(0.6, 0.6, 0.6))["adopt"] is False
    assert p5.decide(_diff(0.01, side_high=-0.01), a, _summary(0.6, 0.6, 0.6))["adopt"] is False


def test_with_v2_labels():
    rows = [{"campaign_id": "k", "creator_pid": "c1", "v2_brand": 2, "v2_creator": 3, "v2_source": "pool-v2-val"},
            {"campaign_id": "k", "creator_pid": "c2", "v2_brand": None, "v2_source": None}]
    out, ratings = p5.with_v2_labels(rows)
    assert out[0]["label_sources"] == p5.POOL and out[1]["label_sources"] == ""
    assert ratings[("k", "c1", p5.POOL)].mutual == 2


def test_rescore_and_missing():
    row = {"scored": True, "objective": "A", "sc": 0.8, "S1__value": 1.0, "budget_fit__value": 0.5}
    out = p5.rescore([row], {"A": {"S1": 0.5, "budget_fit": 0.5}})[0]
    assert out["sb"] == pytest.approx(0.75) and out["gate_pass"] is True
    miss = p5.rescore([row], {"A": {"S1": 0.5, "budget_fit": 0.5}}, ("S1",))[0]
    assert miss["sb"] == pytest.approx(0.5)


def test_auc_and_specialist():
    assert p5.auc([3, 4], [1, 2]) == 1.0 and p5.auc([1], [1]) == 0.5 and p5.auc([], [1]) is None
    assert p5.specialist({"food__a": 0.5, "food__b": 0.2, "tech__x": 0.3}) is True
    assert p5.specialist({"food__a": 0.3, "food__b": 0.3, "food__c": 0.3, "tech__x": 0.1}) is False
    assert p5.specialist({}) is None


def test_trainer_rows_exclude_examples_and_missing_flags():
    rows = [{"scored": True, "objective": "A", "campaign_id": "k", "creator_pid": "c", "label_sources": "t",
             "v2_exclude_from_training": False, "S1__value": 0.3},
            {"scored": True, "objective": "A", "campaign_id": "k", "creator_pid": "d", "label_sources": "t",
             "v2_exclude_from_training": True, "S1__value": 0.3}]
    from app.ml.training.matching_experiment.metrics import Rating

    ratings = {("k", "c", "t"): Rating(2, 1), ("k", "d", "t"): Rating(3, 3)}
    out = p5.trainer_rows(rows, ratings, ["S1"])
    assert len(out) == 1 and out[0]["brand"]["S1"] == (0.3, False)


def test_gold_fields_and_recomputed_signals():
    marks = {"subcategories": ["s"], "commercial_intent": "not_stated", "language_groups": ["english"]}
    f = p5.gold_fields(marks)
    assert f == {"subcategory": ["s"], "commercial_intent": [], "language": ["english"]}
    profiles = {("c", "all", "subcategory"): {"shares": {"s": 0.8}, "n": 20}}
    row = {"campaign_id": "k", "creator_pid": "c", "scored": True, "S1__value": 0.1, "S1__missing": False,
           "S5__value": 0.9, "S5__missing": False, "S6__value": 0.5, "S6__missing": True,
           "S10__value": 0.5, "S10__missing": True}
    out = p5.with_fields([row, {**row, "campaign_id": "other"}], {"k": f}, profiles)
    assert out[0]["S1__value"] == pytest.approx(0.8) and out[0]["S5__missing"] is True
    assert out[1]["S1__value"] == 0.1  # campaigns without gold fields unchanged
