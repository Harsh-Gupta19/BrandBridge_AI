"""Matching v3 P2: content alignment, arms, cold-profile copy and report helpers on small synthetic fixtures."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pytest

from app.ml.training.matching_v3 import arms as ar
from app.ml.training.matching_v3 import content_alignment as ca
from app.ml.training.matching_v3 import p2
from app.ml.training.matching_v3.cold import cold_inputs, feature_diff


def post(status="COMPLETED", sub=None, fmt=(), intent=None, commercial=None, tags=()):
    values = {d: [] for d in ("category", "subcategory", "subject_tags", "editorial_formats", "intent",
                              "commercial_intent", "language")}
    if sub:
        values["subcategory"] = [sub]
    values["editorial_formats"] = list(fmt)
    if intent:
        values["intent"] = [intent]
    if commercial:
        values["commercial_intent"] = [commercial]
    values["subject_tags"] = [(t, 0.9) for t in tags]
    return {"status": status, "values": values}


# ---- shrinkage and share components ----------------------------------------------------------------------------------
def test_share_component_weighted_and_shrunk():
    items = [("a", 0.8), ("b", 0.2)]
    # raw 0.8, n = 2, e = 0.2 -> 0.2 * 0.8 + 0.8 * 0.5
    assert ca.share_component(items, ["a"]) == pytest.approx(0.56)
    # n >= 10: no shrinkage
    assert ca.share_component([("a", 0.5)] * 6 + [("b", 0.5)] * 4, ["a"]) == pytest.approx(0.6)


def test_share_component_missing_when_field_empty_or_no_posts():
    assert ca.share_component([("a", 1.0)], []) is None
    assert ca.share_component([], ["a"]) is None


def test_format_component_clips_and_uses_not_wanted():
    items = [("x", 1.0)] * 10 + [("y", 1.0)] * 10
    assert ca.format_component(items, ["x"], []) == pytest.approx(0.5)
    assert ca.format_component(items, ["x"], ["y"]) == pytest.approx(0.0)  # 0.5 - 0.5
    assert ca.format_component(items, [], ["x"]) == pytest.approx(0.0)  # clipped at 0
    assert ca.format_component(items, [], []) is None
    assert ca.format_component([], ["x"], []) is None


def test_tags_component_is_unweighted_share_of_tagged_posts():
    tag_sets = [{"t1"}, {"t2", "t3"}, {"t1", "t4"}, {"t5"}] * 3  # n = 12
    assert ca.tags_component(tag_sets, ["t1"]) == pytest.approx(0.5)
    assert ca.tags_component(tag_sets, []) is None
    assert ca.tags_component([], ["t1"]) is None


# ---- per-post evidence -----------------------------------------------------------------------------------------------
def test_creator_evidence_reads_completed_posts_top_values_and_all_commercial():
    posts = [
        post(sub=("s1", 0.9), fmt=[("f1", 0.3), ("f2", 0.7)], intent=("teach", 0.6), commercial=("organic", 0.8),
             tags=("t1",)),
        post(status="GATED", sub=("s2", 0.9), commercial=("brand_sponsored", 0.7)),
        post(sub=("s3", None), fmt=[("f1", 0.0)]),
    ]
    e = ca.creator_evidence(posts)
    assert e["subcategory"] == [("s1", 0.9)]  # gated post and the unscored one left out
    assert e["editorial_formats"] == [("f2", 0.7)]  # top format by confidence; a zero score does not count
    assert e["intent"] == [("teach", 0.6)]
    assert e["commercial_intent"] == [("organic", 0.8), ("brand_sponsored", 0.7)]  # organic and gated posts count
    assert e["subject_tags"] == [{"t1"}]


# ---- best_post -------------------------------------------------------------------------------------------------------
def test_best_post_raw_is_mean_of_top_3_cosines():
    vectors = np.array([[1.0, 0.0], [0.6, 0.8], [0.0, 1.0], [-1.0, 0.0]])
    # cosines with (0, 1): 0, 0.8, 1, 0 -> top 3 mean = (1 + 0.8 + 0) / 3
    assert ca.best_post_raw(vectors, np.array([0.0, 2.0])) == pytest.approx(1.8 / 3)
    assert ca.best_post_raw(vectors[:2], np.array([1.0, 1.0])) is None  # fewer than 3 posts
    assert ca.best_post_raw(None, np.array([1.0, 0.0])) is None


def test_best_post_pool_percentile_and_small_pool():
    pct = ca.best_post_pool({"a": 0.1, "b": 0.2, "c": 0.3, "d": 0.4, "e": 0.5, "f": None})
    assert pct["a"] == 0.0 and pct["e"] == 1.0 and pct["c"] == 0.5 and pct["f"] is None
    assert set(ca.best_post_pool({"a": 0.1, "b": 0.2, "c": 0.3, "d": 0.4}).values()) == {None}


# ---- combination -----------------------------------------------------------------------------------------------------
def test_combine_renormalises_over_present_components():
    parts = {"sub": 1.0, "best_post": 0.0, "format": None, "intent": None, "commercial": None, "tags": None}
    assert ca.combine(parts) == pytest.approx(0.30 / 0.55)
    full = {"sub": 1.0, "best_post": 1.0, "format": 0.0, "intent": 0.0, "commercial": 1.0, "tags": 1.0}
    assert ca.combine(full) == pytest.approx(0.75)
    assert ca.combine(full, ca.WITHOUT_FI) == pytest.approx(1.0)  # format and intent removed
    assert ca.combine(full, ca.WITHOUT_COMMERCIAL) == pytest.approx(0.65 / 0.9)  # commercial removed


def test_ca_is_neutral_when_no_component_is_present():
    assert ca.combine(dict.fromkeys(ca.COMPONENTS)) == 0.5
    empty_fields = {"subcategories": [], "formats_wanted": [], "formats_not_wanted": [], "intents": [],
                    "commercial_intents": [], "subject_tags": []}
    evidence = ca.creator_evidence([post(sub=("s1", 0.9), commercial=("organic", 0.9))])
    parts = ca.components(evidence, empty_fields, None)
    assert set(parts.values()) == {None} and ca.combine(parts) == 0.5


def test_components_missing_for_creator_without_posts():
    fields = {"subcategories": ["s1"], "intents": ["teach"], "commercial_intents": ["organic"],
              "subject_tags": ["t1"], "formats_wanted": ["f1"], "formats_not_wanted": []}
    parts = ca.components(ca.creator_evidence([]), fields, None)
    assert set(parts.values()) == {None}


def test_weights_sum_to_one():
    assert sum(ca.WEIGHTS.values()) == pytest.approx(1.0)
    assert sum(ar.CF1_BRAND.values()) == pytest.approx(1.0)
    assert sum(ar.CF2_BRAND.values()) == pytest.approx(1.0)
    assert sum(ar.CF_CREATOR.values()) == pytest.approx(1.0)


# ---- arms ------------------------------------------------------------------------------------------------------------
WEIGHTS = {"brand": {"AWARENESS": {"category_fit": 1.0, "budget_fit": 1.0}},
           "creator": {"category_pref": 0.5, "pay_fit": 0.5}, "combine": "harmonic", "gate": 0.5}
ROW = {"objective": "AWARENESS", "category_fit__value": 0.8, "budget_fit__value": 0.4, "reach_fit__value": 0.2,
       "engagement__value": 0.6, "category_pref__value": 1.0, "pay_fit__value": 0.2, "deal_model_fit__value": 1.0,
       "rules_fit__value": 0.5, "workload_fit__value": 0.0}


def test_da():
    assert ar.da(100.0, 200.0) == 0.5
    assert ar.da(300.0, 200.0) == 1.0
    assert ar.da(None, 200.0) == 0.5 and ar.da(100.0, None) == 0.5 and ar.da(100.0, 0.0) == 0.5


def test_cf_and_hy_sides():
    cf1 = ar.score_cf(ROW, 0.6, 0.5, WEIGHTS, ar.CF1_BRAND)
    assert cf1["sb"] == pytest.approx(0.65 * 0.6 + 0.15 * 0.8 + 0.10 * 0.4 + 0.10 * 0.4)
    assert cf1["sc"] == pytest.approx(0.45 * 0.5 + 0.35 * 1.0 + 0.20 * 0.5)
    assert cf1["sr"] == pytest.approx(2 * cf1["sb"] * cf1["sc"] / (cf1["sb"] + cf1["sc"]))
    cf2 = ar.score_cf(ROW, 0.6, 0.5, WEIGHTS, ar.CF2_BRAND)
    assert cf2["sb"] == pytest.approx(0.75 * 0.6 + 0.15 * 0.8 + 0.10 * 0.4)
    hy = ar.score_hy(ROW, 0.6, WEIGHTS)
    assert hy["sb"] == pytest.approx(0.65 * (0.8 + 0.4) / 2 + 0.35 * 0.6)  # B0 weights rescaled to sum 1
    assert hy["sc"] == pytest.approx(0.5 * 1.0 + 0.5 * 0.2) and hy["gate_pass"] is True


# ---- cold-profile copy -----------------------------------------------------------------------------------------------
@dataclass
class _Creator:
    categories: list = field(default_factory=list)
    languages: list = field(default_factory=list)


@dataclass(frozen=True)
class _Pair:
    creator: _Creator


@dataclass(frozen=True)
class _Scoring:
    creator_categories: tuple = ()
    accepted_categories: tuple = ()


@dataclass(frozen=True)
class _Input:
    pair: _Pair
    scoring: _Scoring


@dataclass(frozen=True)
class _Loaded:
    inputs: dict


def test_cold_inputs_blank_profile_categories_only():
    warm = _Loaded({"k": _Input(_Pair(_Creator(["fashion"], ["en"])), _Scoring(("fashion",), ("beauty",)))})
    cold = cold_inputs(warm)
    got = cold.inputs["k"]
    assert got.pair.creator.categories == [] and got.scoring.creator_categories == ()
    assert got.pair.creator.languages == ["en"] and got.scoring.accepted_categories == ("beauty",)
    assert warm.inputs["k"].pair.creator.categories == ["fashion"]  # the warm copy is untouched


def test_feature_diff_counts_changed_columns():
    warm = [{"campaign_id": "c", "creator_pid": "a", "scored": True, "x": 1.0, "y": 2.0},
            {"campaign_id": "c", "creator_pid": "b", "scored": False, "x": 1.0, "y": 2.0}]
    cold = [dict(warm[0], x=0.5), dict(warm[1])]
    out = feature_diff(warm, cold, ["x", "y"])
    assert out["changed"] == {"x": 1} and out["unchanged"] == ["y"] and out["scored_pairs"] == 1
    with pytest.raises(ValueError):
        feature_diff(warm, cold[:1], ["x"])


# ---- report helpers --------------------------------------------------------------------------------------------------
def test_spearman_and_ties():
    assert p2.average_ranks([3.0, 1.0, 3.0]) == [2.5, 1.0, 2.5]
    assert p2.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert p2.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert p2.spearman([1, 2], [1, 2]) is None
    assert p2.spearman([1, 1, 1], [1, 2, 3]) is None


def test_jaccard_and_mean_jaccard():
    assert p2.jaccard(["a", "b"], ["b", "c"]) == pytest.approx(1 / 3)
    assert p2.jaccard([], []) == 1.0
    lists = {"c1": {"B0": ["a", "b"], "CF1": ["a", "b"]}, "c2": {"B0": ["a"], "CF1": ["b"]}}
    assert p2.mean_jaccard(lists, k=2) == {"B0|CF1": 0.5}


def test_da_distribution_flag():
    out = p2.da_distribution([(1.0, False)] * 9 + [(0.5, True)])
    assert out["share_exactly_1"] == 0.9 and out["share_missing"] == 0.1 and out["flag_over_80pct_exactly_1"]


def test_pool_applies_rules_and_budget_filter():
    rows = [{"creator_pid": "a", "scored": True, "status": "ELIGIBLE"},
            {"creator_pid": "b", "scored": True, "status": "REVIEW"},
            {"creator_pid": "c", "scored": False, "status": "EXCLUDED"},
            {"creator_pid": "d", "scored": True, "status": "ELIGIBLE"}]
    got = p2.pool(rows, {"b": 500.0, "d": 2000.0}, 1000.0)
    assert [r["creator_pid"] for r in got] == ["a", "b"]


def test_component_coverage():
    pairs = [{"parts": {"sub": 0.6, "best_post": None, "format": None, "intent": None, "commercial": None,
                        "tags": None}},
             {"parts": dict.fromkeys(ca.COMPONENTS)}]
    out = p2.component_coverage(pairs)
    assert out["sub"] == 0.5 and out["best_post"] == 0.0 and out["none_present"] == 0.5


def test_gate_stats_harness_order_vs_sr_only():
    rows = [{"scored": True, "sb": 0.9, "sc": 0.4, "sr": 0.9, "gate_pass": False, "tie_order": 0},
            {"scored": True, "sb": 0.5, "sc": 0.6, "sr": 0.5, "gate_pass": True, "tie_order": 1},
            {"scored": True, "sb": 0.3, "sc": 0.7, "sr": 0.3, "gate_pass": True, "tie_order": 2}]
    out = p2.gate_stats([rows], k=1)
    assert out["pool_pass_share"] == 0.6667  # rounded to 4 places
    assert out["top10_harness"] == {"pass_share": 1.0, "mean_sb": 0.5, "mean_sc": 0.6}  # below-gate demoted
    assert out["top10_sr_only"] == {"pass_share": 0.0, "mean_sb": 0.9, "mean_sc": 0.4}  # Sr alone


def test_commercial_profile():
    evidence = {"a": {"commercial_intent": [("organic", 1.0), ("brand_sponsored", 1.0)]},
                "b": {"commercial_intent": [("organic", 1.0)]}, "c": {"commercial_intent": []}}
    reqs = {"x": {"derived": {"commercial_intents": ["brand_sponsored"]}},
            "y": {"derived": {"commercial_intents": ["brand_sponsored", "affiliate"]}}}
    out = p2.commercial_profile(evidence, reqs)
    assert out["campaign_values"] == {"brand_sponsored": 2, "affiliate": 1}
    assert out["creators"] == 2 and out["creators_with_any_non_organic_post"] == 1
    assert out["creator_post_share_by_value"]["organic"]["mean"] == 0.75
