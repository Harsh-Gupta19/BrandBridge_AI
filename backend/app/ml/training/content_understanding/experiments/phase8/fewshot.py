"""Phase 8 few-shot methods and metrics (D157-D158), generic over a post-vector matrix V.

Methods give every validation post of the head a score for the NEW label (and, where old-label
predictions change, a new score matrix for the interference check):
  (1) zero-shot  prototype = the label's definition vector (k = 0)
  (2) prototype  prototype = mean of the k example vectors
      subcategory: nearest class mean among the PREDICTED category's children (old children's
      means from the hidden train data); score = cos(new) - max cos(siblings), new label chosen
      when the score > 0 inside the parent category. Tags / format: cos(new).
  (3) head update  the head is refitted on stored vectors with the hidden data + k examples
  (4) full retrain upper bound = the existing model trained with every label

Primary metric: average precision of the new label (threshold-free); secondary: F1 with
2-fold creator cross-fitted thresholds (optimistic for few-shot: fitted on validation).
Interference: macro-F1 over the other measurable labels of the head.
"""

from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments import thresholds as T
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.experiments.phase8.hidden import HIDDEN, PARENT


def unit(x: np.ndarray) -> np.ndarray:
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def new_gold(dim: str, val: pd.DataFrame) -> np.ndarray:
    s = spec(dim)
    j = s.index[HIDDEN[dim]]
    g = s.gold(val)
    return (g == j) if not s.multi else g[:, j]


def ap_and_f1(dim: str, val: pd.DataFrame, score: np.ndarray, decide: np.ndarray | None) -> dict:
    """AP (primary) and F1 (secondary). `decide` = method's own decision; else cross-fitted thr."""
    y = new_gold(dim, val)
    w = val.sample_weight.to_numpy(float)
    ap_ = float(average_precision_score(y, score, sample_weight=w)) if y.any() else float("nan")
    how = "own decision"
    if decide is None:
        thr, _ = T.cross_fit(y[:, None], score[:, None], w, val.creator_pid.to_numpy())
        decide, how = score >= thr[:, 0], "cross-fitted threshold (optimistic)"
    tp, fp, fn = (w * (decide & y)).sum(), (w * (decide & ~y)).sum(), (w * (~decide & y)).sum()
    return {"ap": ap_, "f1": float(2 * tp / max(2 * tp + fp + fn, 1e-12)), "f1_decision": how}


def old_macro(dim: str, val: pd.DataFrame, scores: np.ndarray) -> float:
    """Macro-F1 over the measurable labels other than the hidden one (interference)."""
    s = spec(dim)
    thr = None
    if s.multi:
        thr, _ = T.cross_fit(
            s.gold(val), scores, val.sample_weight.to_numpy(float), val.creator_pid.to_numpy()
        )
    ev = M.evaluate(s, val, scores, thr, n_boot=10)
    rows = [r for r in ev["per_label"] if r["measurable"] and r["label"] != HIDDEN[dim]]
    return float(np.mean([r["f1"] for r in rows]))


def parent_of_prediction(sub_scores: np.ndarray) -> np.ndarray:
    """Predicted category index per post from subcategory scores (sum of children)."""
    return (sub_scores @ ap._parent_matrix()).argmax(1)


def subcategory_ncm(V_val, prototype, sibling_means: dict[str, np.ndarray], hidden_scores) -> tuple:
    """Nearest class mean among the predicted category's children (food_and_cooking only)."""
    s = spec("subcategory")
    cat = spec("category")
    in_parent = parent_of_prediction(hidden_scores) == cat.index[PARENT]
    Vn = unit(V_val)
    sim_new = Vn @ unit(prototype)
    sib = np.stack([Vn @ unit(m) for m in sibling_means.values()], 1)
    score = np.where(in_parent, sim_new - sib.max(1), -2.0)
    decide = score > 0
    new = hidden_scores.copy()
    j = s.index[HIDDEN["subcategory"]]
    new[decide] = 0.0
    new[decide, j] = 1.0
    return score, decide, new


def sibling_means(V_train: np.ndarray, frame_train: pd.DataFrame) -> dict[str, np.ndarray]:
    """Mean vectors of the (hidden-data) children of the parent, from train posts."""
    s = spec("subcategory")
    parent = {lab: lab.split("__")[0] for lab in s.labels}
    sib = [lab for lab in s.labels if parent[lab] == PARENT and lab != HIDDEN["subcategory"]]
    out = {}
    for lab in sib:
        m = (frame_train.subcategory == lab).to_numpy() & (
            frame_train.subcategory_state == "labeled"
        ).to_numpy()
        if m.any():
            out[lab] = V_train[m].mean(0)
    return out


def summarise_repeats(rows: list[dict]) -> dict[str, Any]:
    df = pd.DataFrame(rows)
    out: dict[str, Any] = {}
    for (method, k), g in df.groupby(["method", "k"]):
        out.setdefault(method, {})[int(k)] = {
            c: {"mean": float(g[c].mean()), "sd": float(g[c].std(ddof=1)) if len(g) > 1 else 0.0}
            for c in ("ap", "f1", "old_macro", "seconds")
            if c in g
        }
    return out
