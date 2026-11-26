"""Phase 3 approaches. Each returns validation scores (n_val, L) for one dimension.

B0: majority / class prior (single); empty / most frequent (tags, format).
Z: zero-shot cosine to label vectors ("passage: " label texts, 3 variants).
A: word 1–2 + char 2–5 TF-IDF + structured features -> logistic regression (one-vs-rest for
   tags / format with weak negatives).
B / B+: frozen e5 vectors (+ A's structured features) -> linear probe, kNN or MLP.
Tags / formats are trained positives-only: posts with at least one label; other labels on the same
post are weak negatives with weight `weak_neg` (D69). Every fit uses the 1/n prose weights.
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import scipy.sparse as sp

from app.ml.training.content_understanding.experiments.data import Data, structured
from app.ml.training.content_understanding.experiments.labels import DimSpec, spec
from app.ml.training.content_understanding.taxonomy import load_taxonomy

TEXT_KIND = {"language": "language_input"}  # every other dimension reads model_input
ZS_TEMPERATURE = 0.02


def text_kind(dimension: str) -> str:
    return TEXT_KIND.get(dimension, "model_input")


def _softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def sqrt_class_weights(y: np.ndarray, sw: np.ndarray, n_classes: int) -> np.ndarray:
    counts = np.bincount(y, weights=sw, minlength=n_classes)
    w = 1.0 / np.sqrt(np.maximum(counts, 1e-9))
    per = w[y]
    return per / np.average(per, weights=sw)


@lru_cache(maxsize=1)
def _parent_matrix() -> np.ndarray:
    sub, cat = spec("subcategory"), spec("category")
    parent = {
        t["id"]: t["parent_id"] for t in load_taxonomy()["terms"] if t["kind"] == "subcategory"
    }
    P = np.zeros((len(sub.labels), len(cat.labels)), dtype=np.float32)
    for i, s in enumerate(sub.labels):
        if parent[s] in cat.index:
            P[i, cat.index[parent[s]]] = 1
    return P


def parent_consistent(
    sub_scores: np.ndarray, cat_scores: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Subcategory restricted to the children of the predicted category.

    The predicted category is argmax of `cat_scores` if given, else of the summed child scores.
    Returns (renormalised subcategory scores, predicted category index).
    """
    P = _parent_matrix()
    cats = (cat_scores if cat_scores is not None else sub_scores @ P).argmax(1)
    keep = P[:, cats].T
    out = sub_scores * keep + 1e-9 * keep
    return out / out.sum(1, keepdims=True), cats


@dataclass
class Rows:
    train: np.ndarray  # bool masks over the frame
    holdout: np.ndarray
    val: np.ndarray


def rows(data: Data, s: DimSpec, use_holdout_for_training: bool) -> Rows:
    m = s.mask(data.frame)
    train = m & (data.train | (data.holdout if use_holdout_for_training else False))
    return Rows(train=train, holdout=m & data.holdout, val=m & data.validation)


def _targets(s: DimSpec, data: Data, sel: np.ndarray):
    return s.gold(data.frame[sel])


def _multi_weights(Y: np.ndarray, sw: np.ndarray, weak_neg: float) -> np.ndarray:
    """Per (post, label) weights: positives sw, weak negatives weak_neg * sw."""
    return np.where(Y, 1.0, weak_neg) * sw[:, None]


# ---------- B0 ----------


def b0(s: DimSpec, data: Data, variant: str, seed: int) -> np.ndarray:
    r = rows(data, s, True)
    sw = data.frame.sample_weight.to_numpy(dtype=float)
    n_val, L = int(r.val.sum()), len(s.labels)
    if not s.multi:
        y = _targets(s, data, r.train)
        freq = np.bincount(y, weights=sw[r.train], minlength=L)
        if variant == "majority":
            out = np.zeros((n_val, L))
            out[:, freq.argmax()] = 1
            return out
        if variant == "prior":
            p = freq / freq.sum()
            draw = np.random.default_rng(seed).choice(L, n_val, p=p)
            out = np.zeros((n_val, L))
            out[np.arange(n_val), draw] = 1
            return out
    else:
        Y = _targets(s, data, r.train)
        freq = (Y * sw[r.train][:, None]).sum(0)
        if variant == "empty":
            return np.zeros((n_val, L))
        if variant == "most_frequent":
            out = np.zeros((n_val, L))
            out[:, freq.argmax()] = 1
            return out
    raise ValueError(f"B0 variant {variant!r} not defined for {s.name}")


# ---------- Z ----------


def zero_shot(s: DimSpec, data: Data, vectors_dir: Path, variant: str) -> dict[str, Any]:
    store = np.load(Path(vectors_dir) / f"labels_{variant}.npz")
    ids = json.loads((Path(vectors_dir) / f"labels_{variant}.json").read_text())
    r = rows(data, s, True)
    X = data.vectors[text_kind(s.name)][r.val]

    def cos(dim):
        lab = store[dim].astype(np.float32)
        if list(ids[dim]["ids"]) != list(spec(dim).labels):
            raise ValueError(f"label order differs for {dim}")
        return X @ lab.T

    raw = cos(s.name)
    if s.multi:
        return {"scores": raw, "threshold_on": "cosine"}
    probs = _softmax(raw / ZS_TEMPERATURE)
    if s.name == "subcategory":
        cat = _softmax(cos("category") / ZS_TEMPERATURE)
        probs, cats = parent_consistent(probs, cat)
        return {"scores": probs, "category_pred": cats}
    return {"scores": probs}


# ---------- A: TF-IDF + structured ----------


class TfidfFeatures:
    """Word 1–2 + char 2–5 TF-IDF fitted on train texts only; structured features appended."""

    def __init__(self, data: Data, kind: str, *, max_word=200_000, max_char=300_000):
        from sklearn.feature_extraction.text import TfidfVectorizer

        col = "model_input_256" if kind == "model_input" else "language_input"
        texts = data.frame[col].to_numpy()
        fit_rows = data.split("train")
        self.word = TfidfVectorizer(
            ngram_range=(1, 2), min_df=3, sublinear_tf=True, max_features=max_word, dtype=np.float32
        )
        self.char = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(2, 5),
            min_df=3,
            sublinear_tf=True,
            max_features=max_char,
            dtype=np.float32,
        )
        self.word.fit(texts[fit_rows])
        self.char.fit(texts[fit_rows])
        self.X = sp.hstack(
            [self.word.transform(texts), self.char.transform(texts)], format="csr", dtype=np.float32
        )
        self.n_text = self.X.shape[1]

    def with_structured(self, data: Data, dimension: str) -> sp.csr_matrix:
        S = structured(data, dimension)
        mu, sd = S[data.split("train")].mean(0), S[data.split("train")].std(0) + 1e-6
        return sp.hstack([self.X, sp.csr_matrix((S - mu) / sd)], format="csr", dtype=np.float32)


def _proba_full(clf, X, n_classes):
    p = clf.predict_proba(X)
    out = np.zeros((X.shape[0], n_classes))
    out[:, clf.classes_] = p
    return out


def fit_single(X_tr, y, w, X_va, C: float, max_iter: int, seed: int, n_classes: int) -> np.ndarray:
    """One multinomial logistic regression; one BLAS thread, so serial == parallel exactly."""
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits

    with threadpool_limits(1):
        clf = LogisticRegression(C=C, max_iter=max_iter, tol=1e-3, random_state=seed)
        clf.fit(X_tr, y, sample_weight=w)
        return _proba_full(clf, X_va, n_classes)


def fit_binary(X_tr, y, w, X_va, C: float, max_iter: int, seed: int) -> np.ndarray:
    """One one-vs-rest label (liblinear for sparse A, lbfgs for dense B); one BLAS thread."""
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits

    with threadpool_limits(1):
        clf = LogisticRegression(
            C=C,
            max_iter=max_iter,
            tol=1e-3,
            random_state=seed,
            solver="liblinear" if sp.issparse(X_tr) else "lbfgs",
        )
        clf.fit(X_tr, y, sample_weight=w)
        return clf.predict_proba(X_va)[:, 1]


def single_inputs(s: DimSpec, data: Data, X, params: dict[str, Any]):
    r = rows(data, s, True)
    sw = data.frame.sample_weight.to_numpy(dtype=float)
    y = _targets(s, data, r.train)
    w = sw[r.train] * (
        sqrt_class_weights(y, sw[r.train], len(s.labels))
        if params.get("class_weight") == "sqrt"
        else 1.0
    )
    return X[r.train], y, w, X[r.val]


def finish_single(s: DimSpec, probs: np.ndarray) -> dict[str, Any]:
    if s.name == "subcategory":
        probs, cats = parent_consistent(probs)
        return {"scores": probs, "category_pred": cats}
    return {"scores": probs}


def linear(
    s: DimSpec, data: Data, X, params: dict[str, Any], seed: int, n_jobs: int = 1
) -> dict[str, Any]:
    """Logistic regression for A (sparse X) and B/B+ probe (dense X). Uses all of train.
    `n_jobs` parallelises the one-vs-rest labels (joblib/loky); results equal the serial run."""
    max_iter = params.get("max_iter", 300)
    if not s.multi:
        X_tr, y, w, X_va = single_inputs(s, data, X, params)
        return finish_single(
            s, fit_single(X_tr, y, w, X_va, params["C"], max_iter, seed, len(s.labels))
        )
    r = rows(data, s, True)
    sw = data.frame.sample_weight.to_numpy(dtype=float)
    X_tr, X_va = X[r.train], X[r.val]
    Y = _targets(s, data, r.train)
    W = _multi_weights(Y, sw[r.train], params["weak_neg"])
    probs = np.zeros((int(r.val.sum()), len(s.labels)))
    todo = [j for j in range(len(s.labels)) if Y[:, j].any()]
    if n_jobs == 1:
        cols = [fit_binary(X_tr, Y[:, j], W[:, j], X_va, params["C"], max_iter, seed) for j in todo]
    else:
        from joblib import Parallel, delayed

        cols = Parallel(n_jobs=n_jobs, backend="loky", max_nbytes="1M")(
            delayed(fit_binary)(X_tr, Y[:, j], W[:, j], X_va, params["C"], max_iter, seed)
            for j in todo
        )
    for j, c in zip(todo, cols, strict=True):
        probs[:, j] = c
    return {"scores": probs}


# ---------- B / B+ heads ----------


def dense_inputs(data: Data, dimension: str, plus: bool) -> np.ndarray:
    V = data.vectors[text_kind(dimension)]
    if not plus:
        return V
    S = structured(data, dimension)
    mu, sd = S[data.split("train")].mean(0), S[data.split("train")].std(0) + 1e-6
    return np.hstack([V, (S - mu) / sd]).astype(np.float32)


def knn(s: DimSpec, data: Data, X: np.ndarray, params: dict[str, Any]) -> dict[str, Any]:
    """Cosine kNN, distance-weighted (similarity × prose weight), on all of train."""
    r = rows(data, s, True)
    sw = data.frame.sample_weight.to_numpy(dtype=float)
    Xn = X / np.linalg.norm(X, axis=1, keepdims=True).clip(1e-9)
    A, Q = Xn[r.train], Xn[r.val]
    L, k = len(s.labels), params["k"]
    Ytr = _targets(s, data, r.train)
    Ytr = Ytr.astype(np.float32) if s.multi else np.eye(L, dtype=np.float32)[Ytr]
    wtr = sw[r.train].astype(np.float32)
    out = np.zeros((len(Q), L), dtype=np.float32)
    for start in range(0, len(Q), 2048):
        sims = Q[start : start + 2048] @ A.T
        top = np.argpartition(-sims, k, axis=1)[:, :k]
        ts = np.take_along_axis(sims, top, 1).clip(0)
        wt = ts * wtr[top]
        out[start : start + 2048] = np.einsum("nk,nkl->nl", wt, Ytr[top]) / wt.sum(
            1, keepdims=True
        ).clip(1e-9)
    if s.name == "subcategory":
        probs, cats = parent_consistent(out)
        return {"scores": probs, "category_pred": cats}
    return {"scores": out}


def mlp(s: DimSpec, data: Data, X: np.ndarray, params: dict[str, Any], seed: int) -> dict[str, Any]:
    """One hidden layer (256), dropout; trained on train minus the creator holdout, early stopping
    on the holdout's weighted loss (D68)."""
    import torch
    from torch import nn

    torch.manual_seed(seed)
    np.random.seed(seed)
    r = rows(data, s, False)
    sw = data.frame.sample_weight.to_numpy(dtype=np.float32)
    L = len(s.labels)

    def tensors(sel):
        x = torch.from_numpy(X[sel].astype(np.float32))
        y = _targets(s, data, sel)
        y = torch.from_numpy(y.astype(np.float32) if s.multi else y)
        return x, y, torch.from_numpy(sw[sel])

    xt, yt, wt = tensors(r.train)
    xh, yh, wh = tensors(r.holdout)
    model = nn.Sequential(
        nn.Linear(X.shape[1], 256), nn.ReLU(), nn.Dropout(params["dropout"]), nn.Linear(256, L)
    )
    opt = torch.optim.AdamW(
        model.parameters(), lr=params["lr"], weight_decay=params.get("weight_decay", 0.0)
    )
    weak = params.get("weak_neg", 1.0)

    def loss_fn(logits, y, w):
        if s.multi:
            pw = torch.where(y > 0, torch.ones_like(y), torch.full_like(y, weak)) * w[:, None]
            return (
                nn.functional.binary_cross_entropy_with_logits(logits, y, reduction="none") * pw
            ).sum() / pw.sum()
        return (nn.functional.cross_entropy(logits, y, reduction="none") * w).sum() / w.sum()

    best, best_state, bad = float("inf"), None, 0
    g = torch.Generator().manual_seed(seed)
    for _epoch in range(params.get("max_epochs", 40)):
        model.train()
        for idx in torch.randperm(len(xt), generator=g).split(512):
            opt.zero_grad()
            loss_fn(model(xt[idx]), yt[idx], wt[idx]).backward()
            opt.step()
        model.eval()
        with torch.no_grad():
            hl = float(loss_fn(model(xh), yh, wh))
        if hl < best - 1e-4:
            best, best_state, bad = hl, {k: v.clone() for k, v in model.state_dict().items()}, 0
        else:
            bad += 1
            if bad >= params.get("patience", 3):
                break
    model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        logits = model(torch.from_numpy(X[rows(data, s, False).val].astype(np.float32)))
        probs = (torch.sigmoid(logits) if s.multi else torch.softmax(logits, 1)).numpy()
    out = {"scores": probs, "epochs": _epoch + 1, "holdout_loss": best}
    if s.name == "subcategory":
        out["scores"], out["category_pred"] = parent_consistent(probs)
    return out
