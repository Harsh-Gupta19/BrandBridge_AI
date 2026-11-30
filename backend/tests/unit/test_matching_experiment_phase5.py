"""Phase 5 pieces on synthetic data: label counts, the creator-side refit with fixed weights, the v5
circularity flag and the gate sweep."""

from __future__ import annotations

import numpy as np
import pytest

from app.core.matching.config import load_matching_config
from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import phase5 as p5
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment import training as tr
from app.ml.training.matching_experiment.features_cache import BRAND_FEATURES, CREATOR_FEATURES

CONFIG = load_matching_config("scoring-v2")


def _row(i, source, objective="AWARENESS", **values):
    rng = np.random.default_rng(i)
    row = {"campaign_id": f"c{i % 20}", "creator_pid": f"p{i}", "scored": True, "objective": objective,
           "label_sources": source, "tie_order": i, "gate_pass": True, "view": "clean", "followers": 1000.0,
           "split": "train"}
    for f in BRAND_FEATURES + CREATOR_FEATURES:
        row[f"{f}__value"], row[f"{f}__confidence"], row[f"{f}__missing"] = float(rng.uniform()), 1.0, False
    for k, v in values.items():
        row[f"{k}__value"] = v
    return row


def test_label_counts_per_objective_and_side():
    rows = [_row(1, "pairs-v4-ai-train"), _row(2, "pairs-v4-ai-train", "SALES"), dict(_row(3, "pairs-v4-ai-train"), scored=False)]
    ratings = {(r["campaign_id"], r["creator_pid"], "pairs-v4-ai-train"): mx.Rating(2, 1) for r in rows}
    out = p5.label_counts(rows, ratings, ("pairs-v4-ai-train",))
    assert out["AWARENESS"] == {"labels": 2, "scored": 1, "brand_positive": 1, "creator_positive": 0}
    assert out["SALES"]["labels"] == 1


def test_creator_refit_keeps_fixed_weights_and_learns_the_predictive_feature():
    rows, ratings = [], {}
    for i in range(300):
        deal = float(np.random.default_rng(5000 + i).integers(0, 2))
        row = _row(i, "pairs-v4-ai-train", deal_model_fit=deal)
        rows.append(row)
        ratings[(row["campaign_id"], row["creator_pid"], "pairs-v4-ai-train")] = mx.Rating(3, 3 if deal else 0)
    tune = [dict(r, label_sources="pairs-v4-ai-val", split="validation") for r in rows]
    tune_r = {(c, p, "pairs-v4-ai-val"): v for (c, p, _), v in ratings.items()}
    base = sc.weights_from_config(CONFIG)
    fixed = ("values_fit", "brand_pref")
    fit = tr.refit_creator(rows, ratings, tune, tune_r, base, fixed=fixed, train_sources=("pairs-v4-ai-train",),
                           tune_sources=("pairs-v4-ai-val",), k=5, gate_threshold=0.5, resamples=20)
    w = fit.weights.creator
    assert all(w[f] == base.creator[f] for f in fixed)
    assert sum(w.values()) == pytest.approx(1.0, abs=1e-4)
    assert max((f for f in w if f not in fixed), key=w.get) == "deal_model_fit"
    assert fit.weights.brand == base.brand


def test_circular_v5_pairs_are_flagged_by_deal_or_pay():
    rows = [_row(1, "pairs-v5-ai-val", deal_model_fit=0.0, pay_fit=1.0),
            _row(2, "pairs-v5-ai-val", deal_model_fit=1.0, pay_fit=0.6),
            _row(3, "pairs-v5-ai-val", deal_model_fit=1.0, pay_fit=1.0),
            _row(4, "pairs-v4-ai-val", deal_model_fit=0.0, pay_fit=1.0)]
    flagged = p5.circular_pairs(rows, "pairs-v5-ai-val")
    assert flagged == {("c1", "p1"), ("c2", "p2")}
    ratings = {("c1", "p1", "pairs-v5-ai-val"): mx.Rating(0, 0), ("c4", "p4", "pairs-v4-ai-val"): mx.Rating(0, 0)}
    assert set(p5.without(ratings, flagged, "pairs-v5-ai-val")) == {("c4", "p4", "pairs-v4-ai-val")}


def test_gate_sweep_counts_both_error_directions():
    rows = [dict(_row(i, "pairs-v4-ai-val"), sc=sc_value, campaign_id="c") for i, sc_value in
            enumerate((0.42, 0.48, 0.52, 0.58))]
    ratings = {("c", f"p{i}", "pairs-v4-ai-val"): mx.Rating(3, 3 if i in (1, 3) else 0) for i in range(4)}
    out = p5.gate_sweep(rows, ratings, {"v4": ("pairs-v4-ai-val",)}, (0.45, 0.5))["v4"]
    assert out["creator_positive"] == 2 and out["creator_negative"] == 2
    at_045, at_050 = out["thresholds"]
    assert (at_045["positive_below"], at_045["negative_above"]) == (0.0, 0.5)
    assert (at_050["positive_below"], at_050["negative_above"]) == (0.5, 0.5)


def test_topk_changes_split_within_and_cross_source():
    from app.ml.training.matching_experiment import diagnostics as dg

    a = [("p1", "v4"), ("p2", "v4"), ("p3", "v5"), ("p4", "v5")]
    b = [("p1", "v4"), ("p4", "v5"), ("p2", "v4"), ("p3", "v5")]
    assert dg.topk_changes(a, b, 2) == {"changes": 1, "within": 0, "cross": 1}  # p4 (v5) replaces p2 (v4)
    assert dg.hybrid_order(a, b) == [("p1", "v4"), ("p2", "v4"), ("p4", "v5"), ("p3", "v5")]
    assert dg.topk_changes(a, [("p2", "v4"), ("p1", "v4"), ("p3", "v5"), ("p4", "v5")], 2)["changes"] == 0


def test_decomposition_attributes_a_pure_source_reordering_to_cross_source():
    from app.ml.training.matching_experiment import diagnostics as dg

    def row(pid, source, sr):
        return {"campaign_id": "c", "creator_pid": pid, "label_sources": source, "scored": True, "gate_pass": True,
                "sr": sr, "tie_order": int(pid[1:])}

    ratings = {("c", "p1", "s4"): mx.Rating(3, 3), ("c", "p2", "s4"): mx.Rating(1, 1),
               ("c", "p3", "s5"): mx.Rating(0, 0), ("c", "p4", "s5"): mx.Rating(0, 0)}
    a = [row("p3", "s5", 0.9), row("p4", "s5", 0.8), row("p1", "s4", 0.7), row("p2", "s4", 0.6)]
    b = [row("p3", "s5", 0.1), row("p4", "s5", 0.05), row("p1", "s4", 0.7), row("p2", "s4", 0.6)]
    out = dg.decomposition(a, b, ratings, ("s4", "s5"), 2, 20)
    assert out["within_source"]["mean"] == 0.0 and out["cross_source"]["mean"] > 0
    assert out["total"]["mean"] == out["cross_source"]["mean"]


def test_stratified_averages_the_sources_with_equal_weight():
    per = {"v4": {"c1": {"ndcg_mutual": 0.6, "ndcg_brand": None, "ndcg_creator": 1.0, "mismatch": 0.0, "bands": []}},
           "v5": {"c1": {"ndcg_mutual": 1.0, "ndcg_brand": 0.5, "ndcg_creator": None, "mismatch": 0.2, "bands": []},
                  "c2": {"ndcg_mutual": 0.4, "ndcg_brand": 0.4, "ndcg_creator": 0.4, "mismatch": 0.0, "bands": []}}}
    out = mx.stratified(per, ("v4", "v5"))
    assert out["c1"]["ndcg_mutual"] == pytest.approx(0.8) and out["c1"]["ndcg_brand"] == 0.5
    assert out["c1"]["ndcg_creator"] == 1.0 and out["c2"]["ndcg_mutual"] == 0.4
