"""S2 category confidence (D200 proposal): validation only, stored scores, no retraining.

Under S2 (D199) the category is the parent of C1's subcategory. Its confidence is C1's
calibrated category probability of that parent: the temperature-calibrated C1 subcategory
distribution summed over the parent's children. Checked exactly as the selection checked A
(phase5: 2-fold creator cross-fitted temperature, weighted top-label ECE, cross-fitted τ for 90 %
coverage) and compared with today's A on the same posts:

  - ECE of the S2 category confidence (and A's)
  - τ for 90 % coverage per fold, the coverage reached
  - error on answered posts, S2 vs A, with a paired creator bootstrap (1,000, seed 20261126)

C1 computes p(subcategory) = p_C1(category) × p_C1(subcategory | category), so the raw marginal
over the children equals C1's own category head; this is checked on the stored scores.

    python -m app.ml.training.content_understanding.experiments.phase10.s2_confidence
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments.phase5 import abstain as AB
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase10.consistency import Hierarchy

N_BOOT = 1000
SEED = 20261126


def marginal(sub_probs: np.ndarray, h: Hierarchy) -> np.ndarray:
    """(n, S) subcategory probabilities -> (n, C) category probabilities (sum over children)."""
    out = np.zeros((len(sub_probs), len(h.categories)))
    np.add.at(out.T, h.parent, sub_probs.T)
    return out


def ece(conf: np.ndarray, correct: np.ndarray, weights: np.ndarray,
        bins: int = M.ECE_BINS) -> float:
    """Weighted top-label ECE with equal-width bins (the phase5 `reliability` formula), for a
    confidence that is not necessarily the max of a distribution."""
    b = np.minimum((conf * bins).astype(int), bins - 1)
    total, out = weights.sum(), 0.0
    for k in range(bins):
        sel = b == k
        if sel.any():
            w = weights[sel]
            out += w.sum() / total * abs((w * correct[sel]).sum() / w.sum()
                                         - (w * conf[sel]).sum() / w.sum())
    return float(out)


def operating_point(conf, correct, weights, creators) -> dict[str, Any]:
    """Cross-fitted τ for 90 % coverage, then coverage and error on answered posts."""
    tau, taus = AB.cross_fit_tau(conf, weights, creators)
    at = AB.at_tau(conf, correct, weights, tau)
    keep = ~at.pop("abstain")
    return {"tau": taus, **at, "_keep": keep}


def _per_creator(values: np.ndarray, creators: np.ndarray, n: int) -> np.ndarray:
    out = np.zeros((n, values.shape[1]))
    np.add.at(out, creators, values)
    return out


def bootstrap_error(keep_a, err_a, keep_b, err_b, weights, creators, n_creators,
                    n_boot=N_BOOT, seed=SEED) -> dict[str, Any]:
    """Error on answered posts for a and b, and a − b, over the same creator resamples."""
    w = weights
    stats = _per_creator(np.stack([w * keep_a, w * keep_a * err_a,
                                   w * keep_b, w * keep_b * err_b], 1), creators, n_creators)
    boot = M._resample(n_creators, n_boot, seed) @ stats
    ra, rb = boot[:, 1] / boot[:, 0], boot[:, 3] / boot[:, 2]

    def ci(v):
        return [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]

    return {"a_ci95": ci(ra), "b_ci95": ci(rb), "diff_ci95": ci(ra - rb)}


def evaluate(pa, pc_sub, pc_cat, h: Hierarchy, gold_cat, gold_sub, weights, creator_ids
             ) -> dict[str, Any]:
    codes, creators = np.unique(np.asarray(creator_ids), return_inverse=True)
    # C1's raw marginal vs its own category head (the identity of its subcategory inference)
    raw_marg = marginal(pc_sub, h)
    identity = {"max_abs_diff_marginal_vs_c1_category_head": float(np.abs(raw_marg - pc_cat).max()),
                "argmax_agreement": float(np.mean(raw_marg.argmax(1) == pc_cat.argmax(1)))}
    # S2: calibrated subcategory (temperature cross-fitted on the subcategory labels)
    cal_sub, t_sub = CAL.cross_fit_temperature(pc_sub, gold_sub, weights, creator_ids)
    sub = cal_sub.argmax(1)
    cat_s2 = h.parent[sub]
    conf_s2 = marginal(cal_sub, h)[np.arange(len(sub)), cat_s2]
    ok_s2 = (cat_s2 == gold_cat).astype(float)
    # today's A: the same procedure on A's category scores
    cal_a, t_a = CAL.cross_fit_temperature(pa, gold_cat, weights, creator_ids)
    cat_a, conf_a = cal_a.argmax(1), cal_a.max(1)
    ok_a = (cat_a == gold_cat).astype(float)
    op_s2 = operating_point(conf_s2, ok_s2, weights, creator_ids)
    op_a = operating_point(conf_a, ok_a, weights, creator_ids)
    boot = bootstrap_error(op_s2["_keep"], 1 - ok_s2, op_a["_keep"], 1 - ok_a,
                           weights, creators, len(codes))
    both = op_s2["_keep"] & op_a["_keep"]
    return {
        "posts": len(pa), "creators": len(codes),
        "c1_identity": identity,
        "s2_category_is_max_of_marginal": float(np.mean(
            marginal(cal_sub, h).argmax(1) == cat_s2)),
        "S2": {"temperature_subcategory": t_sub, "ece": ece(conf_s2, ok_s2, weights),
               "ece_meets_0.05": ece(conf_s2, ok_s2, weights) <= CAL.ECE_TARGET,
               **{k: v for k, v in op_s2.items() if k != "_keep"},
               "risk_covered_ci95": boot["a_ci95"]},
        "A_today": {"temperature": t_a, "ece": ece(conf_a, ok_a, weights),
                    "ece_check_vs_phase5_reliability": CAL.reliability(cal_a, gold_cat, weights)["ece"],
                    **{k: v for k, v in op_a.items() if k != "_keep"},
                    "risk_covered_ci95": boot["b_ci95"]},
        "risk_covered_S2_minus_A": {"diff": op_s2["risk_covered"] - op_a["risk_covered"],
                                    "ci95": boot["diff_ci95"]},
        "answered_by_both": float(weights[both].sum() / weights.sum()),
        "answered_disagreement": {
            "S2_only": int((op_s2["_keep"] & ~op_a["_keep"]).sum()),
            "A_only": int((~op_s2["_keep"] & op_a["_keep"]).sum())},
    }


def run(out_path: Path | None = None) -> dict[str, Any]:
    from app.ml.training.content_understanding.bundles.check import RUNS, stored_scores
    from app.ml.training.content_understanding.dataset_io import load_dataset
    from app.ml.training.content_understanding.experiments.labels import spec
    from app.ml.training.content_understanding.experiments.phase3 import DATASET

    cs, ss = spec("category"), spec("subcategory")
    ds = load_dataset(DATASET, ("validation",))
    if set(ds.split) != {"validation"}:
        raise RuntimeError("validation only")
    ds = ds[cs.mask(ds) & ss.mask(ds)].sort_values("post_id").reset_index(drop=True)
    c1_run = next(RUNS.glob("*_C_C1-bundle-cpu_multitask_s13_ba95e018"))
    c1_cat = pd.read_parquet(c1_run / "predictions_val_category.parquet").set_index("post_id")
    h = Hierarchy.from_labels(cs.labels, ss.labels)
    res = evaluate(stored_scores("category", ds.post_id), stored_scores("subcategory", ds.post_id),
                   c1_cat.loc[list(ds.post_id)][list(cs.labels)].to_numpy(np.float64), h,
                   cs.gold(ds), ss.gold(ds), ds.sample_weight.to_numpy(float),
                   ds.creator_pid.to_numpy())
    res["data"] = "validation, stored scores: A category c1b6cf8e, C1 subcategory and category ba95e018"
    if out_path is not None:
        out_path.write_text(json.dumps(res, indent=2, default=float))
        res["file_sha256"] = hashlib.sha256(out_path.read_bytes()).hexdigest()
    return res


if __name__ == "__main__":  # pragma: no cover
    from app.ml.training.content_understanding.bundles.assemble import LOCAL

    print(json.dumps(run(LOCAL / "phase10" / "s2_confidence_v1.json"), indent=2, default=float))
