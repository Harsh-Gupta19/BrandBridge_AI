"""Matching v2 Gate 2 (cross-model, N09) agreement."""

from app.ml.training.matching_v2 import gate2 as g2


def test_agreement_perfect_and_shifted():
    a = [0, 1, 2, 3, 0, 1, 2, 3]
    same = g2.agreement(a, a, resamples=50)
    assert same["quadratic_kappa"] == 1.0 and same["exact"] == 1.0 and same["within_1"] == 1.0
    shifted = g2.agreement(a, [min(3, x + 1) for x in a], resamples=50)
    assert shifted["exact"] < 1 and shifted["within_1"] == 1.0 and shifted["mean_difference_b_minus_a"] > 0
    lo, hi = shifted["kappa_ci95"]
    assert lo <= shifted["quadratic_kappa"] <= hi


def test_gate_2_needs_both_sides():
    a = {f"k{i}": {"brand": i % 4, "creator": (i * 3) % 4} for i in range(20)}
    b = {k: {"brand": v["brand"], "creator": 3 - v["creator"]} for k, v in a.items()}
    result = g2.compare(a, b, sorted(a), resamples=50)
    decision = g2.gate_2(result)
    assert decision["sides"]["brand"]["pass"] is True
    assert decision["sides"]["creator"]["pass"] is False and decision["pass"] is False


def test_profile_categories_and_dominant_category():
    card = "Headline\ncategories beauty, tech · languages en · country IN\ntopics: x"
    assert g2.profile_categories(card) == ["beauty", "tech"]
    assert g2.profile_categories("categories - · languages en") == []
    shares = {"food__recipes": 0.4, "food__street": 0.2, "travel__trips": 0.5}
    assert g2.dominant_category(shares) == "food"
    assert g2.dominant_category({}) is None
