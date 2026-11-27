"""Phase 8: the three held-out labels, hidden from training and added back with k examples.

Hiding (train split only; validation keeps its gold so the new labels are scored against it):
  subcategory   restaurants_and_eating_out -> its parent's `food_and_cooking_other`
  subject_tags  street_food removed from the targets (a post left with no tag is unlabelled)
  format        comparison removed (likewise)
Few-shot examples: train posts that carry the label, at most ONE per creator, seeded per
(label, k, repeat).
"""

import hashlib

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import data as D

HIDDEN = {
    "subcategory": "food_and_cooking__restaurants_and_eating_out",
    "subject_tags": "street_food",
    "editorial_format": "comparison",
}
OTHER = "food_and_cooking__food_and_cooking_other"
PARENT = "food_and_cooking"
KS = (0, 5, 10, 20, 50, 100)
REPEATS = 5


def has_label(frame: pd.DataFrame, dim: str) -> np.ndarray:
    lab = HIDDEN[dim]
    col = frame[dim]
    ok = (frame[f"{dim}_state"] == "labeled").to_numpy()
    if dim == "subcategory":
        return ok & (col == lab).to_numpy()
    return ok & col.map(lambda v: v is not None and lab in list(v)).to_numpy()


def hide(frame: pd.DataFrame) -> pd.DataFrame:
    """The training targets without the three labels (validation untouched)."""
    f = frame.copy()
    tr = (f.split == "train").to_numpy()
    sub = tr & has_label(f, "subcategory")
    f.loc[sub, "subcategory"] = OTHER
    for dim in ("subject_tags", "editorial_format"):
        lab = HIDDEN[dim]
        rows = np.flatnonzero(tr & has_label(f, dim))
        col = f[dim].copy()
        for i in rows:
            col.iat[i] = [x for x in col.iat[i] if x != lab]
        f[dim] = col
    return f


def examples(frame: pd.DataFrame, dim: str, k: int, repeat: int) -> np.ndarray:
    """Row positions of k train posts with the label, from k distinct creators."""
    if k == 0:
        return np.array([], dtype=int)
    tr = (frame.split == "train").to_numpy() & has_label(frame, dim)
    pos = np.flatnonzero(tr)
    seed = int(hashlib.sha256(f"p8:{dim}:{k}:{repeat}".encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)  # stable across processes (unlike hash())
    creators = frame.creator_pid.to_numpy()[pos]
    uniq = np.unique(creators)
    pick = rng.choice(uniq, size=min(k, len(uniq)), replace=False)
    out = []
    for c in pick:
        cand = pos[creators == c]
        out.append(int(rng.choice(cand)))
    return np.array(sorted(out), dtype=int)


def add_back(
    hidden: pd.DataFrame, original: pd.DataFrame, dim: str, rows: np.ndarray
) -> pd.DataFrame:
    """The hidden frame with the label restored on the k example rows only."""
    f = hidden.copy()
    lab = HIDDEN[dim]
    if dim == "subcategory":
        f.loc[f.index[rows], "subcategory"] = lab
        return f
    col = f[dim].copy()
    for i in rows:
        cur = list(col.iat[i]) if col.iat[i] is not None else []
        col.iat[i] = cur + ([lab] if lab not in cur else [])
    f[dim] = col
    f.loc[f.index[rows], f"{dim}_state"] = original[f"{dim}_state"].iloc[rows].to_numpy()
    return f


def with_frame(data: D.Data, frame: pd.DataFrame) -> D.Data:
    return D.Data(frame=frame, prior=data.prior, vectors=data.vectors)
