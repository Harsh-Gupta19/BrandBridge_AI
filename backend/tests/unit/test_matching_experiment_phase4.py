"""Phase 4 pieces on synthetic data: cosine distributions, the selection rule, the brand-side refit."""

from __future__ import annotations

import numpy as np
import pytest

from app.core.matching.config import load_matching_config
from app.ml.training.matching_experiment import cosines as cs
from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment import selection as sl
from app.ml.training.matching_experiment import training as tr
from app.ml.training.matching_experiment.features_cache import BRAND_FEATURES, CREATOR_FEATURES

CONFIG = load_matching_config("scoring-v2")


def test_cosine_distribution_reports_clipping_shares():
    out = cs.distribution([0.5, 0.75, 0.8, 0.95], 0.70, 0.92)
    assert out["n"] == 4 and out["below_low"] == 0.25 and out["above_high"] == 0.25
    assert cs.distribution([], 0.7, 0.92) == {"n": 0}
    assert cs.cosine([1, 0], [0, 1]) == 0.0 and cs.cosine(None, [1]) is None
    assert cs.best_cluster_cosine([[1, 0], [0.6, 0.8]], [0, 1]) == pytest.approx(0.8)


def _est(mean, low, high):
    return {"mean": mean, "ci95": [low, high], "n": 10}


def _diff(mutual, brand=(-0.01, 0.02), creator=(-0.01, 0.02)):
    return {"combined": {"ndcg_mutual": _est(0.03, *mutual), "ndcg_brand": _est(0, *brand),
                         "ndcg_creator": _est(0, *creator)}}


def _sums(v4, v5):
    return {"v4": {"ndcg_mutual": {"mean": v4}}, "v5": {"ndcg_mutual": {"mean": v5}}}


def test_the_rule_adopts_only_when_every_condition_holds():
    base = _sums(0.80, 0.80)
    assert sl.decide(_diff((0.01, 0.05)), base, _sums(0.82, 0.81))["adopt"]
    assert not sl.decide(_diff((-0.01, 0.05)), base, _sums(0.82, 0.81))["adopt"]  # CI includes 0
    assert not sl.decide(_diff((0.01, 0.05)), base, _sums(0.82, 0.79))["adopt"]  # lower on v5
    out = sl.decide(_diff((0.01, 0.05), creator=(-0.05, -0.01)), base, _sums(0.82, 0.81))
    assert not out["adopt"] and out["significant_side_drop"]["ndcg_creator"]


def _row(i, campaign, reach, source="pairs-v4-ai-train"):
    rng = np.random.default_rng(i)
    row = {"campaign_id": campaign, "creator_pid": f"p{i}", "scored": True, "objective": "AWARENESS",
           "label_sources": source, "tie_order": i, "gate_pass": True, "view": "clean", "followers": 1000.0}
    for f in BRAND_FEATURES + CREATOR_FEATURES:
        row[f"{f}__value"], row[f"{f}__confidence"], row[f"{f}__missing"] = float(rng.uniform()), 1.0, False
    row["reach_fit__value"] = reach
    return row


def test_trainer_rows_and_refit_learn_the_feature_that_predicts_the_label():
    rows, ratings = [], {}
    for i in range(240):
        reach = float(np.random.default_rng(1000 + i).uniform())
        row = _row(i, f"c{i % 30}", reach)
        rows.append(row)
        ratings[(row["campaign_id"], row["creator_pid"], "pairs-v4-ai-train")] = mx.Rating(3 if reach > 0.5 else 0, 3)
    assert len(tr.trainer_rows(rows, ratings, "pairs-v4-ai-train")) == 240
    tune = [dict(r, label_sources="pairs-v4-ai-val") for r in rows]
    tune_ratings = {(c, p, "pairs-v4-ai-val"): v for (c, p, _), v in ratings.items()}
    base = sc.weights_from_config(CONFIG)
    refit = tr.refit_brand(rows, ratings, tune, tune_ratings, base, train_source="pairs-v4-ai-train",
                           tune_sources=("pairs-v4-ai-val",), k=5, gate_threshold=0.5, resamples=20)
    learned = refit.weights.brand["AWARENESS"]
    assert max(learned, key=learned.get) == "reach_fit" and refit.n_rows == 240
    assert refit.weights.creator == base.creator and refit.weights.brand["SALES"] == base.brand["SALES"]
    assert {g["l2"] for g in refit.grid} == {1e-4, 1e-3, 1e-2, 1e-1, 1.0}


def test_with_brand_keeps_unlearned_objectives():
    base = sc.weights_from_config(CONFIG)
    out = tr.with_brand(base, {"AWARENESS": {"reach_fit": 1.0}})
    assert out.brand["AWARENESS"] == {"reach_fit": 1.0} and out.brand["SALES"] == base.brand["SALES"]


def test_category_variants_profile_summary_and_mix():
    from app.ml.training.matching_experiment import phase4 as p4

    rows = [{"campaign_id": "c", "creator_pid": "a", "scored": True, "category_fit__value": 0.4,
             "category_fit__missing": False, "category_fit__confidence": 1.0},
            {"campaign_id": "c", "creator_pid": "b", "scored": True, "category_fit__value": 0.5,
             "category_fit__missing": True, "category_fit__confidence": 0.0},
            {"campaign_id": "c", "creator_pid": "z", "scored": False, "category_fit__value": None,
             "category_fit__missing": None, "category_fit__confidence": None}]
    fit = {("c", "a"): (0.9, False), ("c", "b"): (0.5, True)}
    assert p4.with_category(rows, fit, "profile") == rows
    summary = p4.with_category(rows, fit, "summary")
    assert summary[0]["category_fit__value"] == 0.9 and summary[1]["category_fit__missing"]
    mix = p4.with_category(rows, fit, "mix")
    assert mix[0]["category_fit__value"] == 0.9 and not mix[0]["category_fit__missing"]
    assert mix[1]["category_fit__missing"] and mix[1]["category_fit__confidence"] == 0.0
    assert mix[2] == rows[2]


def test_content_on_vs_off_refits_both_and_applies_the_rule():
    from app.ml.training.matching_experiment import phase4 as p4

    train, val, ratings = [], [], {}
    for i in range(160):
        reach = float(np.random.default_rng(2000 + i).uniform())
        t = dict(_row(i, f"t{i % 20}", reach), split="train")
        v = dict(_row(1000 + i, f"v{i % 20}", reach, source="pairs-v4-ai-val"), split="validation")
        train.append(t)
        val.append(v)
        ratings[(t["campaign_id"], t["creator_pid"], "pairs-v4-ai-train")] = mx.Rating(3 if reach > 0.5 else 0, 3)
        ratings[(v["campaign_id"], v["creator_pid"], "pairs-v4-ai-val")] = mx.Rating(3 if reach > 0.5 else 0, 3)
    caches = {"off": train + val, "old": train + val}
    out = p4.content_on_vs_off(caches, "old", ratings, ratings, sc.weights_from_config(CONFIG), k=5, resamples=20,
                               gate_threshold=0.5)
    diff = out["on_vs_off"]["differences"]["all"]["combined"]["ndcg_mutual"]
    assert diff["mean"] == 0.0 and not out["on_vs_off"]["decision"]["adopt"]
    assert set(out["refits"]) == {"off", "old"}


def test_the_rule_can_use_the_stratified_set():
    diff = {"stratified": {"ndcg_mutual": _est(0.01, -0.01, 0.03), "ndcg_brand": _est(0, -0.01, 0.01),
                           "ndcg_creator": _est(0, -0.01, 0.01)}, **_diff((0.01, 0.05))}
    assert sl.decide(diff, _sums(0.8, 0.8), _sums(0.82, 0.81))["adopt"]
    out = sl.decide(diff, _sums(0.8, 0.8), _sums(0.82, 0.81), main="stratified")
    assert not out["adopt"] and out["main"] == "stratified"
