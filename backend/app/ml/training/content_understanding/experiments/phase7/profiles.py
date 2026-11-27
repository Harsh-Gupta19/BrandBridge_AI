"""Phase 7: creator profiles from stored validation predictions (D149-D152).

Methods (one weight vector per post, summed per creator, normalised to shares):
  M1  hard counts: the argmax label of each post (production `summarise_creator` today)
  M2  confidence-weighted: the calibrated probability vector of each post
  M3  M2 x within-creator 1/n prose weight x recency 0.5 ** (age_days / H)
  M4  M3 without the posts that abstain (calibrated top probability < tau, Phase 5)

The reference profile uses the annotated labels of the same posts with M1 (D152: the reference
carries the same label noise). Content areas follow production: share >= MIN_SHARE and at least
MIN_POSTS posts (weighted: share x posts), at most MAX_AREAS, `unclear` excluded.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.core import content_policy as policy

SPONSORED = ("brand_sponsored", "affiliate_marketplace")  # D151: third-party paid relations
SPONSORED_HEAVY = 0.35  # production reciprocal.authenticity tolerance (D151)
LANG_MIN_SHARE, LANG_MIN_POSTS = 0.10, 3  # languages a creator "has" for R4
METHODS = ("M1", "M2", "M3", "M4")
HALF_LIVES = (90, 180, 365, None)  # None = no recency decay


@dataclass
class Posts:
    """One dimension's validation posts with a system's calibrated probabilities."""

    labels: list[str]
    creator: np.ndarray  # (n,) creator id
    probs: np.ndarray  # (n, L) calibrated probabilities (rows may be all zero = no prediction)
    gold: np.ndarray  # (n,) gold label index
    prose_weight: np.ndarray  # (n,) 1/n prose weights
    age_days: np.ndarray  # (n,) days before the creator's latest post
    abstain: np.ndarray  # (n,) bool, calibrated top probability < tau


def post_weights(p: Posts, method: str, half_life: float | None) -> tuple[np.ndarray, np.ndarray]:
    """(per-post label weight matrix, per-post scalar weight) for a method."""
    if method == "M1":
        onehot = np.zeros_like(p.probs)
        has = p.probs.max(1) > 0
        onehot[np.flatnonzero(has), p.probs[has].argmax(1)] = 1.0
        return onehot, has.astype(float)
    mat = p.probs
    scalar = np.ones(len(mat))
    if method in ("M3", "M4"):
        scalar = p.prose_weight * (0.5 ** (p.age_days / half_life) if half_life else 1.0)
    if method == "M4":
        scalar = scalar * (~p.abstain)
    return mat, scalar


def shares(mat: np.ndarray, scalar: np.ndarray, creator: np.ndarray) -> pd.DataFrame:
    """Per-creator normalised shares (rows: creators)."""
    df = pd.DataFrame(mat * scalar[:, None])
    df["creator"] = creator
    total = df.groupby("creator").sum()
    s = total.sum(1).replace(0, np.nan)
    return total.div(s, axis=0).fillna(0.0)


def posts_per_creator(creator: np.ndarray, scalar: np.ndarray) -> pd.Series:
    return pd.Series(scalar > 0, index=creator).groupby(level=0).sum()


def areas(share_row: np.ndarray, n_posts: float, labels: list[str]) -> set[str]:
    order = np.argsort(-share_row)
    out = []
    for j in order[: policy.MAX_AREAS]:
        lab = labels[j]
        if lab in policy.EXCLUDED_CATEGORIES:
            continue
        if share_row[j] >= policy.MIN_SHARE and share_row[j] * n_posts >= policy.MIN_POSTS:
            out.append(lab)
    return set(out)


def langs(share_row: np.ndarray, n_posts: float, labels: list[str]) -> set[str]:
    return {
        labels[j]
        for j in range(len(labels))
        if share_row[j] >= LANG_MIN_SHARE and share_row[j] * n_posts >= LANG_MIN_POSTS
    }


def js(p: np.ndarray, q: np.ndarray) -> float:
    m = (p + q) / 2

    def kl(a, b):
        mask = a > 0
        return float((a[mask] * np.log2(a[mask] / np.maximum(b[mask], 1e-12))).sum())

    return 0.5 * kl(p, m) + 0.5 * kl(q, m)


def jaccard(a: set, b: set) -> float:
    return 1.0 if not a and not b else len(a & b) / len(a | b)


def kappa(x: np.ndarray, y: np.ndarray) -> float:
    x, y = np.asarray(x, bool), np.asarray(y, bool)
    po = float((x == y).mean())
    pe = float(x.mean() * y.mean() + (1 - x.mean()) * (1 - y.mean()))
    return 0.0 if pe >= 1 else (po - pe) / (1 - pe)
