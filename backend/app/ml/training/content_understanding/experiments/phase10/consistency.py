"""Category–subcategory consistency mini-experiment (D198, pre-registered).

A predicts the category and C1 the subcategory independently, so C1's subcategory can belong to
another category. Four ways to make them agree are compared on VALIDATION ONLY, from the stored
validation scores of the selected systems (no retraining, no test data):

  S1 category-first   A's category; C1's best child of it (renormalised over the children)
  S2 subcategory-first C1's subcategory; category = its parent
  S3 joint            argmax over (c, s child of c) of log p_A(c) + w·log p_C1(s|c),
                      w ∈ {0.5, 1, 2} by 2-fold creator cross-fitting
  S4 independent      today's labels; the subcategory is withheld when inconsistent

Labels at full coverage (argmax, no τ abstain); `today` = the independent argmax pair. Metrics
follow the selection (pooled macro-F1 over measurable labels, sample weights, creator bootstrap
1,000 × seed 20261126). The rule in D198 picks the proposal; nothing here changes a bundle.

    python -m app.ml.training.content_understanding.experiments.phase10.consistency
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import metrics as M

WEIGHTS = (0.5, 1.0, 2.0)
DEFAULT_W = 1.0
ORDER = ("S1", "S4", "S3", "S2")  # simpler first (D198 tie rule)
N_BOOT = 1000
SEED = 20261126
EPS = 1e-12
WITHHELD = -1


@dataclass(frozen=True)
class Hierarchy:
    categories: list[str]
    subcategories: list[str]
    parent: np.ndarray  # (S,) category index of each subcategory

    @classmethod
    def from_labels(cls, categories, subcategories) -> Hierarchy:
        cats = list(categories)
        parent = np.array([cats.index(s.split("__")[0]) for s in subcategories])
        return cls(cats, list(subcategories), parent)

    def children(self, c: int) -> np.ndarray:
        return np.flatnonzero(self.parent == c)


# ---- strategies: (category index, subcategory index or WITHHELD) per post ----


def today(pa: np.ndarray, pc: np.ndarray, h: Hierarchy):
    return pa.argmax(1), pc.argmax(1)


def s1_category_first(pa, pc, h):
    cat = pa.argmax(1)
    masked = np.where(h.parent[None, :] == cat[:, None], pc, -np.inf)
    return cat, masked.argmax(1)


def s2_subcategory_first(pa, pc, h):
    sub = pc.argmax(1)
    return h.parent[sub], sub


def joint_scores(pa, pc, h, w: float) -> np.ndarray:
    """(n, S): log p_A(parent(s)) + w·log p_C1(s | parent(s))."""
    child_mass = np.zeros_like(pa)
    np.add.at(child_mass.T, h.parent, pc.T)
    cond = pc / np.maximum(child_mass[:, h.parent], EPS)
    return np.log(np.maximum(pa[:, h.parent], EPS)) + w * np.log(np.maximum(cond, EPS))


def s3_joint(pa, pc, h, w: float):
    sub = joint_scores(pa, pc, h, w).argmax(1)
    return h.parent[sub], sub


def s4_withhold(pa, pc, h):
    cat, sub = today(pa, pc, h)
    return cat, np.where(h.parent[sub] == cat, sub, WITHHELD)


# ---- metrics ----


def _onehot(idx: np.ndarray, n: int) -> np.ndarray:
    out = np.zeros((len(idx), n), bool)
    ok = idx >= 0
    out[np.flatnonzero(ok), idx[ok]] = True  # a withheld label is an all-false row (FN only)
    return out


@dataclass
class Frame:
    gold_cat: np.ndarray
    gold_sub: np.ndarray
    weights: np.ndarray
    creators: np.ndarray  # 0..n_creators-1
    n_creators: int
    measurable_cat: np.ndarray
    measurable_sub: np.ndarray


def _counts(gold, pred, n_labels, fr: Frame) -> np.ndarray:
    spec = SimpleNamespace(multi=True, labels=range(n_labels))
    return M.creator_counts(spec, _onehot(gold, n_labels), _onehot(pred, n_labels),
                            fr.weights, fr.creators, fr.n_creators)


def per_creator(cat, sub, h: Hierarchy, fr: Frame) -> dict[str, np.ndarray]:
    """Per-creator sufficient statistics; any resample of creators sums them."""
    w = fr.weights
    joint = (cat == fr.gold_cat) & (sub == fr.gold_sub)
    consistent = (sub == WITHHELD) | (h.parent[np.maximum(sub, 0)] == cat)
    agg = np.zeros((fr.n_creators, 3))
    np.add.at(agg, fr.creators, np.stack([w, w * joint, w * consistent], 1))
    return {"cat": _counts(fr.gold_cat, cat, len(h.categories), fr),
            "sub": _counts(fr.gold_sub, sub, len(h.subcategories), fr), "agg": agg}


def scores(stats: dict[str, np.ndarray], fr: Frame, mult: np.ndarray | None = None
           ) -> dict[str, np.ndarray]:
    """Point values (mult None) or one value per resample (mult (B, n_creators))."""
    def total(x):
        return x.sum(0) if mult is None else np.tensordot(mult, x, axes=1)

    agg = total(stats["agg"])
    return {
        "category_macro_f1": M.f1_scores(total(stats["cat"]), fr.measurable_cat)["macro_f1"],
        "subcategory_macro_f1": M.f1_scores(total(stats["sub"]), fr.measurable_sub)["macro_f1"],
        "joint_accuracy": agg[..., 1] / agg[..., 0],
        "consistency_rate": agg[..., 2] / agg[..., 0],
    }


# ---- S3 weight by 2-fold creator cross-fitting ----


def creator_fold(creator_ids) -> np.ndarray:
    """0/1 per post from a seeded hash of the (pseudonymised) creator id."""
    return np.array([int(hashlib.sha256(f"D198:{c}".encode()).hexdigest(), 16) % 2
                     for c in creator_ids])


def crossfit_s3(pa, pc, h, fr: Frame, folds: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict]:
    cat = np.empty(len(pa), int)
    sub = np.empty(len(pa), int)
    chosen = {}
    for f in (0, 1):
        other = folds != f
        sub_fr = Frame(fr.gold_cat[other], fr.gold_sub[other], fr.weights[other],
                       fr.creators[other], fr.n_creators, fr.measurable_cat, fr.measurable_sub)
        by_w = {}
        for w in WEIGHTS:
            c, s = s3_joint(pa[other], pc[other], h, w)
            by_w[w] = float(scores(per_creator(c, s, h, sub_fr), sub_fr)["subcategory_macro_f1"])
        best = max(by_w.values())
        w_f = DEFAULT_W if by_w[DEFAULT_W] == best else next(w for w in WEIGHTS if by_w[w] == best)
        here = folds == f
        cat[here], sub[here] = s3_joint(pa[here], pc[here], h, w_f)
        chosen[f"fold_{f}"] = {"w": w_f, "other_fold_subcategory_macro_f1": by_w}
    return cat, sub, chosen


# ---- the comparison and the D198 rule ----


def _ci(v: np.ndarray) -> list[float]:
    return [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]


def compare(pa, pc, h: Hierarchy, fr: Frame, folds: np.ndarray, *,
            n_boot: int = N_BOOT, seed: int = SEED) -> dict[str, Any]:
    preds = {"today": today(pa, pc, h), "S1": s1_category_first(pa, pc, h),
             "S2": s2_subcategory_first(pa, pc, h), "S4": s4_withhold(pa, pc, h)}
    s3c, s3s, chosen = crossfit_s3(pa, pc, h, fr, folds)
    preds["S3"] = (s3c, s3s)
    mult = M._resample(fr.n_creators, n_boot, seed)
    stats = {k: per_creator(c, s, h, fr) for k, (c, s) in preds.items()}
    point = {k: {m: float(v) for m, v in scores(st, fr).items()} for k, st in stats.items()}
    boot = {k: scores(st, fr, mult) for k, st in stats.items()}
    t_cat, t_sub = preds["today"]
    out: dict[str, Any] = {"posts": len(pa), "creators": fr.n_creators, "n_boot": n_boot,
                           "seed": seed, "s3_weights": chosen, "strategies": {}}
    for k, (c, s) in preds.items():
        row = {**point[k],
               "ci95": {m: _ci(v) for m, v in boot[k].items()},
               "category_changed_vs_today": int((c != t_cat).sum()),
               "subcategory_changed_vs_today": int((s != t_sub).sum()),
               "subcategory_withheld": int((s == WITHHELD).sum())}
        if k != "today":
            row["vs_today"] = {m: {"diff": point[k][m] - point["today"][m],
                                   "ci95": _ci(boot[k][m] - boot["today"][m])}
                               for m in point[k]}
        out["strategies"][k] = row
    out["pairwise"] = {f"{a}-{b}": {m: {"diff": point[a][m] - point[b][m],
                                        "ci95": _ci(boot[a][m] - boot[b][m])}
                                    for m in ("category_macro_f1", "subcategory_macro_f1",
                                              "joint_accuracy")}
                       for i, a in enumerate(ORDER) for b in ORDER[i + 1:]}
    out["decision"] = decide(point, boot)
    return out


def decide(point: dict, boot: dict) -> dict[str, Any]:
    """D198: eligible = category F1 not significantly lower than today; then the highest
    subcategory macro-F1 and joint accuracy; ties → simpler (S1 < S4 < S3 < S2)."""
    cat = "category_macro_f1"
    eligible = [k for k in ORDER if _ci(boot[k][cat] - boot["today"][cat])[1] >= 0]
    if not eligible:
        return {"eligible": [], "candidates": [], "winner": "today",
                "reason": "no strategy keeps category macro-F1"}
    cand = list(eligible)
    leaders = {}
    for m in ("subcategory_macro_f1", "joint_accuracy"):
        best = max(eligible, key=lambda k: point[k][m])
        leaders[m] = best
        cand = [k for k in cand if k == best or _ci(boot[best][m] - boot[k][m])[0] <= 0]
    if cand:
        winner, reason = cand[0], "simplest in the candidate set"
    else:
        winner = leaders["subcategory_macro_f1"]
        reason = "empty candidate set: highest subcategory macro-F1"
    return {"eligible": eligible, "leaders": leaders, "candidates": cand, "winner": winner,
            "reason": reason}


# ---- runner (validation only) ----


def run(out_path: Path | None = None) -> dict[str, Any]:
    from app.ml.training.content_understanding.bundles.check import stored_scores
    from app.ml.training.content_understanding.dataset_io import load_dataset
    from app.ml.training.content_understanding.experiments.labels import spec
    from app.ml.training.content_understanding.experiments.phase3 import DATASET

    cs, ss = spec("category"), spec("subcategory")
    ds = load_dataset(DATASET, ("validation",))
    if set(ds.split) != {"validation"}:
        raise RuntimeError("validation only")
    ds = ds[cs.mask(ds) & ss.mask(ds)].sort_values("post_id").reset_index(drop=True)
    pa = stored_scores("category", ds.post_id)
    pc = stored_scores("subcategory", ds.post_id)
    h = Hierarchy.from_labels(cs.labels, ss.labels)
    codes, creators = np.unique(ds.creator_pid.to_numpy(), return_inverse=True)
    fr = Frame(cs.gold(ds), ss.gold(ds), ds.sample_weight.to_numpy(float), creators, len(codes),
               np.array(cs.measurable), np.array(ss.measurable))
    result = compare(pa, pc, h, fr, creator_fold(ds.creator_pid))
    result["data"] = "validation, stored scores of the selected systems (A category, C1 subcategory)"
    if out_path is not None:
        out_path.write_text(json.dumps(result, indent=2, default=float))
    return result


if __name__ == "__main__":  # pragma: no cover
    from app.ml.training.content_understanding.bundles.assemble import LOCAL

    res = run(LOCAL / "phase10" / "consistency_v1.json")
    print(json.dumps({k: res[k] for k in ("posts", "creators", "s3_weights", "decision")},
                     indent=2, default=float))
    print(pd.DataFrame({k: {m: v[m] for m in ("category_macro_f1", "subcategory_macro_f1",
                                               "joint_accuracy", "consistency_rate")}
                        for k, v in res["strategies"].items()}).T.round(4))
