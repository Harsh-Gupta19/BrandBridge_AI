"""Phase 6 pieces on synthetic data: the LambdaMART set-up (groups never cross sources), the weighted-mean
share choice, and how a pass is attributed."""

from __future__ import annotations

import numpy as np
import pytest

from app.core.matching.config import load_matching_config
from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import phase6 as p6
from app.ml.training.matching_experiment import ranker as rk
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment.features_cache import FEATURES

CONFIG = load_matching_config("scoring-v2")


def _row(i, campaign, source, reach, split="train"):
    rng = np.random.default_rng(i)
    row = {"campaign_id": campaign, "creator_pid": f"p{i}", "scored": True, "objective": "AWARENESS",
           "label_sources": source, "tie_order": i, "gate_pass": True, "view": "clean", "followers": 1000.0,
           "split": split}
    for f in FEATURES:
        row[f"{f}__value"], row[f"{f}__confidence"], row[f"{f}__missing"] = float(rng.uniform()), 1.0, False
    row["reach_fit__value"] = reach
    return row


def _data(n=120, source="pairs-v4-ai-train", split="train"):
    rows, ratings = [], {}
    for i in range(n):
        reach = float(np.random.default_rng(900 + i).uniform())
        row = _row(i, f"c{i % 12}", source, reach, split)
        rows.append(row)
        ratings[(row["campaign_id"], row["creator_pid"], source)] = mx.Rating(3 if reach > 0.5 else 0, 3)
    return rows, ratings


def test_training_groups_are_campaign_by_source_and_sorted():
    rows, ratings = _data(20)
    extra = dict(_row(99, "c0", "pairs-v5-ai-train", 0.9), creator_pid="q99")
    ratings[("c0", "q99", "pairs-v5-ai-train")] = mx.Rating(2, 2)
    x, y, qid, groups = rk.training_set(rows + [extra], ratings, ("pairs-v4-ai-train", "pairs-v5-ai-train"))
    assert groups == 13 and x.shape == (21, len(rk.COLUMNS)) and list(qid) == sorted(qid)
    assert y.max() == 3.0


LAMBDAMART_CHECK = """
import json
import numpy as np
from app.ml.training.matching_experiment import metrics as mx, ranker as rk
from app.ml.training.matching_experiment.config import HarnessConfig
from tests.unit.test_matching_experiment_phase6 import _data

rows, ratings = _data()
tune = [dict(r, label_sources="pairs-v4-ai-val", split="validation") for r in rows]
tune_r = {(c, p, "pairs-v4-ai-val"): v for (c, p, _), v in ratings.items()}
cfg = HarnessConfig(ranker_max_depth=(2,), ranker_n_estimators=(30,), ranker_learning_rate=(0.1,))
fits = [rk.tune(rows, ratings, tune, tune_r, train_sources=("pairs-v4-ai-train",), tune_sources=("pairs-v4-ai-val",),
                config=cfg, k=5, resamples=20) for _ in range(2)]
imp = rk.importances(fits[0].model)
same = [r["sr"] for r in rk.scored_rows(tune, fits[0].model)] == [r["sr"] for r in rk.scored_rows(tune, fits[1].model)]
print(json.dumps({"top": max(imp, key=imp.get), "same": same}))
"""


def test_lambdamart_learns_the_predictive_feature_and_is_deterministic():
    """Run in a fresh process with one OpenMP thread: XGBoost and torch (loaded by other tests) crash otherwise."""
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parents[2]
    out = subprocess.run([sys.executable, "-c", LAMBDAMART_CHECK], cwd=backend, capture_output=True, text=True,
                         timeout=300, env={**os.environ, "OMP_NUM_THREADS": "1"})
    assert out.returncode == 0, out.stderr[-2000:]
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result == {"top": "reach_fit__value", "same": True}


def test_fitting_refuses_when_torch_is_loaded_without_one_openmp_thread(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "torch", object())
    monkeypatch.setenv("OMP_NUM_THREADS", "4")
    with pytest.raises(rk.OpenMPConflictError):
        rk.check_openmp()
    monkeypatch.setenv("OMP_NUM_THREADS", "1")
    rk.check_openmp()


def test_weighted_share_is_chosen_on_the_tuning_set():
    rows, ratings = _data(source="pairs-v4-ai-val", split="validation")
    out = p6.choose_share(rows, sc.weights_from_config(CONFIG), ratings, (0.3, 0.5, 0.7), gate_threshold=0.5, k=5,
                          resamples=20)
    assert out["share"] in (0.3, 0.5, 0.7) and len(out["grid"]) == 3


def _est(mean, low, high):
    return {"mean": mean, "ci95": [low, high], "n": 5}


def test_carried_by_flags_cross_source_and_circular_passes():
    result = {"decision": {"adopt": True}, "decomposition": {"within_source": _est(0.01, -0.01, 0.03)},
              "without_circular": {"decision": {"adopt": False}}}
    assert p6.carried_by(result) == {"adopted": True, "only_cross_source": True, "only_with_circular_pairs": True}
    result = {"decision": {"adopt": True}, "decomposition": {"within_source": _est(0.02, 0.005, 0.04)}}
    assert p6.carried_by(result) == {"adopted": True, "only_cross_source": False, "only_with_circular_pairs": False}


def test_best_adopted_falls_back_to_the_default():
    def res(adopt, mean):
        return {"decision": {"adopt": adopt}, "b": {"all": {"combined": {"ndcg_mutual": {"mean": mean}}}}}

    assert p6.best_adopted({"x": res(False, 0.9)}, "harmonic") == "harmonic"
    assert p6.best_adopted({"x": res(True, 0.8), "y": res(True, 0.85)}, "harmonic") == "y"
