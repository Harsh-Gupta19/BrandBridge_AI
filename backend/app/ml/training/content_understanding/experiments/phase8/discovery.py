"""Phase 8 discovery (D158): cluster the validation posts a model does not cover confidently.

Pool: subcategory — predicted `*_other` or calibrated top probability < tau (Phase 5 code);
tags / format — no label above the cross-fitted thresholds, or top score in the lowest 20%.
Vectors: frozen e5 (L2-normalised), PCA to 50 dimensions (fitted on the pool), scikit-learn
HDBSCAN (min_cluster_size 15, min_samples 5). Keywords: c-TF-IDF over the cleaned body, words
used by >= 5 distinct creators in the pool (keeps names out).

  simulated  under the hidden-label B models: does each held-out label form a cluster?
             best cluster by F1 against the label's pool posts: purity, recall, pool coverage
  real       under the full B models: candidate topics for taxonomy v1.2 — counts and keywords
             in git; up to 5 example texts per cluster to the private Drive only
"""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.cluster import HDBSCAN
from sklearn.decomposition import PCA

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import thresholds as T
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.experiments.leaderboard import load_scores
from app.ml.training.content_understanding.experiments.phase3 import ROOT
from app.ml.training.content_understanding.experiments.phase5 import abstain as AB
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase6 import run as P6
from app.ml.training.content_understanding.experiments.phase8 import hidden as HD

OUT = ROOT / "data/content_understanding/phase8"
WORD = re.compile(r"[a-zऀ-ॿ]{3,}")
STOP = set(
    "the and for you your with this that are was have has from but not all can our out get how what when its they them their just one more very about into some will also like only".split()
)
MIN_CREATORS = 5
LOW_SHARE = 0.20


def pool_mask(dim: str, val: pd.DataFrame, scores: np.ndarray) -> np.ndarray:
    s = spec(dim)
    w = val.sample_weight.to_numpy(float)
    cr = val.creator_pid.to_numpy()
    if not s.multi:
        cal, _ = CAL.cross_fit_temperature(scores, s.gold(val), w, cr)
        tau, _ = AB.cross_fit_tau(cal.max(1), w, cr)
        pred = np.array(s.labels)[cal.argmax(1)]
        return (cal.max(1) < tau) | np.char.endswith(pred.astype(str), "_other")
    thr, _ = T.cross_fit(s.gold(val), scores, w, cr)
    none = ~(scores >= thr).any(1)
    top = scores.max(1)
    return none | (top <= np.quantile(top, LOW_SHARE))


def cluster(V: np.ndarray) -> np.ndarray:
    X = V / np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-12)
    X = PCA(n_components=min(50, X.shape[1], len(X) - 1), random_state=13).fit_transform(X)
    return HDBSCAN(min_cluster_size=15, min_samples=5).fit_predict(X)


def keywords(
    texts: pd.Series, creators: np.ndarray, labels: np.ndarray, top: int = 10
) -> dict[int, list[str]]:
    words = [set(w for w in WORD.findall(str(t).lower()) if w not in STOP) for t in texts]
    who: dict[str, set] = defaultdict(set)
    for ws, c in zip(words, creators, strict=True):
        for w in ws:
            who[w].add(c)
    ok = {w for w, cs in who.items() if len(cs) >= MIN_CREATORS}
    tf: dict[int, Counter] = defaultdict(Counter)
    for ws, lab in zip(words, labels, strict=True):
        if lab >= 0:
            tf[lab].update(w for w in ws if w in ok)
    total = Counter()
    for c in tf.values():
        total.update(c)
    avg = np.mean([sum(c.values()) for c in tf.values()]) if tf else 1.0
    out = {}
    for lab, c in tf.items():
        n = sum(c.values()) or 1
        scored = {w: (k / n) * np.log(1 + avg / total[w]) for w, k in c.items()}
        out[lab] = [w for w, _ in sorted(scored.items(), key=lambda kv: -kv[1])[:top]]
    return out


def best_cluster(labels: np.ndarray, positive: np.ndarray) -> dict[str, Any]:
    best = {"cluster": None, "f1": 0.0, "purity": 0.0, "recall": 0.0, "size": 0}
    n_pos = int(positive.sum())
    for c in np.unique(labels[labels >= 0]):
        m = labels == c
        tp = int((m & positive).sum())
        if not tp:
            continue
        p, r = tp / m.sum(), tp / max(n_pos, 1)
        f1 = 2 * p * r / (p + r)
        if f1 > best["f1"]:
            best = {"cluster": int(c), "f1": f1, "purity": p, "recall": r, "size": int(m.sum())}
    return best


def simulated(base) -> dict[str, Any]:
    out = {}
    orig = base.frame
    hid = HD.hide(orig)
    for dim in HD.HIDDEN:
        s = spec(dim)
        row = P6.best_p3(dim, "B")
        params = json.loads(row.params)
        data_h = HD.with_frame(base, hid)
        scores = P6.fit_head(data_h, dim, row.variant, params, base.vectors["model_input"])
        vm = ap.rows(base, s, True).val
        val = orig[vm]
        pool = pool_mask(dim, val, scores)
        pos_all = HD.has_label(val, dim)
        V = base.vectors["model_input"][vm][pool]
        labels = cluster(V)
        out[dim] = {
            "label": HD.HIDDEN[dim],
            "pool_posts": int(pool.sum()),
            "label_posts_in_validation": int(pos_all.sum()),
            "pool_coverage": float(pos_all[pool].sum() / max(pos_all.sum(), 1)),
            "clusters": int(labels.max() + 1),
            "noise_share": float((labels < 0).mean()),
            "best_cluster": best_cluster(labels, pos_all[pool]),
        }
        print(json.dumps({dim: out[dim]["best_cluster"]}), flush=True)
    return out


def real(base, private_dir: Path | None) -> dict[str, Any]:
    dim = "subcategory"
    s = spec(dim)
    row = P6.best_p3(dim, "B")
    vm = ap.rows(base, s, True).val
    val = base.frame[vm]
    scores, _ = load_scores(row.run_id, val, s)
    pool = pool_mask(dim, val, scores)
    sub = val[pool]
    labels = cluster(base.vectors["model_input"][vm][pool])
    kw = keywords(sub.body_clean, sub.creator_pid.to_numpy(), labels)
    pred = np.array(s.labels)[scores[pool].argmax(1)]
    clusters = []
    for c in sorted(kw, key=lambda c: -(labels == c).sum()):
        m = labels == c
        clusters.append({
            "cluster": int(c), "posts": int(m.sum()), "creators": int(sub.creator_pid[m].nunique()),
            "keywords": kw[c], "top_predicted_subcategory": Counter(pred[m]).most_common(1)[0][0],
            "platform_share_youtube": float((sub.platform[m] == "YOUTUBE").mean()),
        })  # fmt: skip
    if private_dir is not None:
        rows = []
        for c in kw:
            idx = np.flatnonzero(labels == c)[:5]
            rows += [{"cluster": int(c), "text": str(sub.body_clean.iloc[i])[:300]} for i in idx]
        private_dir.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(rows).to_csv(
            private_dir / "discovery_examples.csv", index=False, encoding="utf-8-sig"
        )
    return {"system": "B", "pool_posts": int(pool.sum()), "clusters": clusters,
            "noise_share": float((labels < 0).mean())}  # fmt: skip


def rediscovered(clusters: list[dict], candidates: list[str]) -> dict[str, Any]:
    """A candidate tag counts as rediscovered when its words (split on _) all appear in one
    cluster's keywords (or one of its words appears and the candidate is a single word)."""
    hits = {}
    for cand in candidates:
        parts = [p for p in cand.lower().split("_") if len(p) >= 3]
        for c in clusters:
            kws = set(c["keywords"])
            if parts and all(p in kws for p in parts):
                hits[cand] = c["cluster"]
                break
    return {"candidates": len(candidates), "rediscovered": len(hits), "matches": hits}


def main(candidates: Path | None = None, private_dir: Path | None = None) -> dict[str, Any]:
    base = P6.load_base()
    res = {"simulated": simulated(base), "real": real(base, private_dir)}
    if candidates is not None:
        res["rediscovery"] = rediscovered(
            res["real"]["clusters"], json.loads(Path(candidates).read_text())
        )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "discovery.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    return res
