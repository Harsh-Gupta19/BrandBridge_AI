"""Matching v3 P3-B: seal check, Gate 3, budget-blindness check, validation batches and drift (synthetic data)."""

from collections import Counter

import pytest

from app.ml.training.matching_v3 import cards as cd
from app.ml.training.matching_v3 import p3b


def _r(cf, bo=3, ca=3):
    return {"content_fit": cf, "brand_overall": bo, "creator_accept": ca}


def test_kappa_on_five_levels():
    assert p3b.kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == 1.0
    assert p3b.kappa([1, 5, 1, 5], [5, 1, 5, 1]) < 0
    assert p3b.kappa([5, 5, 4], [5, 5, 4]) == 1.0  # a 5 is a valid level (v1's kappa had four)


def test_agreement_fields():
    ag = p3b.agreement([1, 2, 3, 4], [1, 2, 4, 2])
    assert ag["exact"] == 0.5 and ag["within_1"] == 0.75 and ag["mean_difference_b_minus_a"] == -0.25
    assert len(ag["kappa_ci95"]) == 2


def test_seal_problems():
    seal = {"seal_sha256": "abc"}
    assert p3b.seal_problems(seal, "abc", "abc") == []
    assert len(p3b.seal_problems(seal, "abd", "abe")) == 2


def test_gate_3_threshold():
    keys = [f"k{i:03d}" for i in range(40)]
    a = {k: _r(1 + i % 5, 1 + i % 5, 1 + i % 5) for i, k in enumerate(keys)}
    assert p3b.gate_3(a, a, keys)["passed"] is True
    b = {k: _r(5 - i % 5, 3, 3) for i, k in enumerate(keys)}
    out = p3b.gate_3(a, b, keys)
    assert out["passed"] is False and set(out["questions"]) == set(p3b.QUESTIONS)


def test_largest_disagreements():
    a = {"k1": _r(1), "k2": _r(3), "k3": _r(5)}
    b = {"k1": _r(5), "k2": _r(3), "k3": _r(4)}
    rows = p3b.largest_disagreements(a, b, n=2)
    assert [r["pair_key"] for r in rows] == ["k1", "k3"] and rows[0]["gap"] == 4


@pytest.mark.parametrize("text,factor,expected", [
    ("fee ₹7,000 per post", 10, "fee ₹70,000 per post"),
    ("total ₹1,34,000–₹1,76,000", 0.1, "total ₹13,400–₹17,600"),
    ("total ₹1,34,000", 10, "total ₹13,40,000"),
    ("cap ₹ 500.", 10, "cap ₹ 5000."),
    ("no amount", 10, "no amount"),
])
def test_change_amounts(text, factor, expected):
    assert p3b.change_amounts(text, factor)[0] == expected


def test_reduced_card_has_no_budget_line_and_ignores_budget_facts():
    facts = {"title": "T", "budget": 400000, "max_rate_inr": 50000, "raw_brief": "Make reels about tea."}
    base = cd.campaign_reduced(facts)
    assert "budget ₹" not in base and "max rate ₹" not in base
    assert cd.campaign_reduced(p3b.budget_changed(facts, 10)) == base
    assert p3b.budget_changed(facts, 10)["budget"] == 4000000


def test_budget_cards_change_only_amounts():
    reduced = {"campaign": "T\n\nBrief:\nPay ₹5,000 for tea reels.", "creator": "C"}
    full = {"campaign": "max rate ₹5,000 · budget ₹50,000\n\nBrief:\nPay ₹5,000 for tea reels.", "creator": "C"}
    out = p3b.budget_cards(reduced, full, 0.1)
    assert out["reduced"]["campaign"].endswith("Pay ₹500 for tea reels.")
    assert out["amounts_changed"] == {"reduced": 1, "full": 3}
    assert p3b.has_brief_amount(reduced["campaign"]) and not p3b.has_brief_amount("T\n\nBrief:\nTea reels.")


def test_budget_sample_and_factors():
    check = [{"pair_key": f"k{i:03d}", "band": b} for i, b in enumerate(["1-10"] * 30 + ["11-50"] * 20 + ["201+"] * 10)]
    keys = p3b.budget_sample(check, "s")
    assert len(keys) == 20 and keys == p3b.budget_sample(check, "s")
    assert Counter(next(p["band"] for p in check if p["pair_key"] == k) for k in keys) == {"1-10": 10, "11-50": 7,
                                                                                            "201+": 3}
    f = p3b.budget_factors(keys)
    assert sorted(Counter(f.values()).values()) == [10, 10]


def test_shift():
    out = p3b.shift({"a": 3, "b": 4, "c": 2}, {"a": 3, "b": 5, "c": 2})
    assert out["mean_abs_change"] == 0.333 and out["changed"] == 1 and out["passed"] is False
    assert p3b.shift({"a": 3}, {"a": 3})["passed"] is True


def test_label_batches_repeats_in_another_batch():
    keys = [f"v{i:03d}" for i in range(1, 913)]
    batches, repeats = p3b.label_batches(keys, "seed")
    assert len(batches) == 9 and len(repeats) == 46
    seen = Counter(k for b in batches for k in b)
    assert set(seen) == set(keys) and {k for k, n in seen.items() if n == 2} == set(repeats)
    assert all(len(set(b)) == len(b) for b in batches)  # a repeat never lands in its own batch
    assert (batches, repeats) == p3b.label_batches(keys, "seed")
    with pytest.raises(ValueError):
        p3b.label_batches(keys[:60], "seed")


def test_drift_and_distributions():
    first = {"a": _r(3, 2, 4), "b": _r(5, 5, 5), "c": _r(1, 1, 2)}
    out = p3b.drift(first, {"a": _r(3, 3, 4), "b": _r(5, 5, 5)})
    assert out["content_fit"]["exact"] == 1.0 and out["brand_overall"]["exact"] == 0.5
    assert p3b.distributions(first)["content_fit"] == {1: 1, 3: 1, 5: 1}
