"""Matching v3 P0: budget filter, pool counts, sample and split, requirement fields, Gate 1, B0 scoring."""

import pytest

from app.ml.training.matching_v3 import arms
from app.ml.training.matching_v3 import eligibility as el
from app.ml.training.matching_v3 import requirements as rq
from app.ml.training.matching_v3 import sample as sm


def test_offer_and_budget_filter():
    assert el.offer(5000, 90000) == 5000.0 and el.offer(None, 90000) == 90000.0 and el.offer(None, None) is None
    assert el.offer(0, 1000) == 1000.0
    assert el.budget_pass(6000, 5000) is False
    assert el.budget_pass(5000, 5000) is True  # no stretch: equal passes, above fails
    assert el.budget_pass(None, 5000) is True and el.budget_pass(9000, None) is True


def test_pool_counts_and_summary():
    statuses = [("k", "a", "ELIGIBLE"), ("k", "b", "REVIEW"), ("k", "c", "EXCLUDED"), ("k", "d", "ELIGIBLE")]
    counts = el.pool_counts(statuses, {"d": 9000.0}, {"k": 5000.0})
    assert counts["k"] == {"pairs": 4, "rules_eligible": 3, "eligible": 2}
    assert el.summary(counts, 15)["under_15"] == 1


def test_largest_remainder():
    q = sm.largest_remainder({"a": 50, "b": 30, "c": 2}, 10, at_least_one=True)
    assert sum(q.values()) == 10 and q["c"] >= 1 and q["a"] > q["b"]
    q2 = sm.largest_remainder({"a": 1, "b": 100}, 5)
    assert sum(q2.values()) == 5 and q2["b"] >= 4


def _campaigns():
    camps = {f"g{i}": {"category": "beauty" if i % 2 else "tech", "gold": True} for i in range(10)}
    camps.update({f"n{i}": {"category": ["beauty", "tech", "food"][i % 3], "gold": False} for i in range(30)})
    return camps


def test_draw_includes_gold_replaces_and_is_seeded():
    camps = _campaigns()
    bad = {"n0", "g3"}
    chosen, log = sm.draw(camps, "s", 20, lambda c: "small pool" if c in bad else None)
    assert len(chosen) == 20 and not bad & set(chosen)
    assert sum(camps[c]["gold"] for c in chosen) == 9  # g3 replaced by a non-gold draw
    assert {r["reason"] for r in log} == {"small pool"}
    assert (chosen, log) == sm.draw(camps, "s", 20, lambda c: "small pool" if c in bad else None)


def test_split_stratified_by_gold_and_category():
    camps = _campaigns()
    chosen, _ = sm.draw(camps, "s", 20, lambda c: None)
    split = sm.split(chosen, camps, "s", {True: 4, False: 4})
    val = [c for c in chosen if split[c] == "validation"]
    assert len(val) == 8 and sum(camps[c]["gold"] for c in val) == 4


def test_fields_gate1_and_text():
    record = {"subcategories": [{"id": "food__recipes"}], "subject_tags": "not_stated",
              "editorial_formats": [{"id": "tutorial"}], "intent": [{"id": "teach"}],
              "commercial_intent": [{"id": "brand_sponsored"}], "language_groups": [{"id": "english"}]}
    f = rq.fields(record, ["food"])
    assert f["subcategories"] == ["food__recipes"] and f["subject_tags"] == [] and f["formats_not_wanted"] == []
    assert rq.gate_1(f) is None and rq.gate_1({**f, "subcategories": []}) == "no subcategory"
    assert rq.gate_1({**f, "categories": []}) == "no category"
    t = rq.text({"platforms": ["INSTAGRAM"], "content_types": ["INSTAGRAM_REEL"]}, f,
                {"food": "Food", "food__recipes": "Recipes", "tutorial": "Tutorial", "teach": "Teach",
                 "english": "English"})
    assert t == ("Instagram reels in Food about Recipes; style: Tutorial; purpose: Teach; brand-sponsored promotion; "
                 "language: English.")
    gold = rq.fields({"subcategories": ["x"], "intent": "not_stated"}, ["food"], rq.GOLD_KEYS)
    assert gold["subcategories"] == ["x"] and gold["intents"] == []


def test_b0_scoring_and_mapping():
    row = {"objective": "A", "a__value": 1.0, "b__value": 0.0, "c__value": 0.6,
           "reach_fit__value": 0.2, "engagement__value": 0.4}
    w = {"brand": {"A": {"a": 0.5, "b": 0.5}}, "creator": {"c": 1.0}, "combine": "harmonic", "gate": 0.5}
    out = arms.score_b0(row, w)
    assert out["sb"] == pytest.approx(0.5) and out["sc"] == pytest.approx(0.6) and out["gate_pass"] is True
    assert out["sr"] == pytest.approx(2 * 0.5 * 0.6 / 1.1)
    assert arms.mean_of(row, arms.RQ) == pytest.approx(0.3)
    assert "brand_pref" in arms.CONSTANT_LEFT_OUT and arms.AFF == ("category_pref",)
