"""V2a and V2b creator clusters (plan spec section 6). Pure (numpy and scikit-learn only).

- V2a: per creator, one cluster per subcategory with >= 5 completed posts (Output01 category not excluded); centre =
  mean of the posts' base-e5 vectors weighted by subcategory confidence x recency weight `0.5^(age_days / 180)`, unit
  norm. A subcategory with fewer posts falls back to the creator's v1 category cluster of that category (when v1 has
  one); those are referenced, not rebuilt.
- V2b: per creator, within each category with >= 10 posts, k-means on the post vectors with
  `k = min(4, floor(n / 10))`, seed 13; a cluster with < 5 posts is merged into the nearest one (cosine of centres),
  repeatedly; centres weighted by recency only, unit norm. A category with fewer than 10 posts falls back to the
  creator's v1 category cluster (when v1 has one), as in V2a (N07), so V2a and V2b differ only in how sub-clusters form.
Posts without a vector are left out. A post without a date gets recency weight 1 (age 0) and is counted.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

import numpy as np


def recency_weight(published: datetime | None, snapshot: datetime, half_life_days: float) -> float:
    """0.5^(age_days / half_life); age is clipped at 0; an unknown date weighs 1."""
    if published is None:
        return 1.0
    age = max(0.0, (snapshot - published).total_seconds() / 86400.0)
    return float(0.5 ** (age / half_life_days))


def weighted_centre(vectors: np.ndarray, weights: Sequence[float]) -> np.ndarray:
    """Unit-norm weighted mean of row vectors; refuses non-positive total weight or a zero / non-finite mean."""
    w = np.asarray(weights, dtype=np.float64)
    if w.shape[0] != vectors.shape[0] or w.sum() <= 0:
        raise ValueError("weights must match the vectors and sum to more than 0")
    mean = (vectors.astype(np.float64) * w[:, None]).sum(axis=0) / w.sum()
    norm = float(np.linalg.norm(mean))
    if not np.isfinite(mean).all() or norm == 0:
        raise ValueError("centre is not a finite non-zero vector")
    return (mean / norm).astype(np.float32)


def v2a(posts: Sequence[Mapping[str, Any]], min_posts: int, v1_categories: set[str]) -> dict[str, Any]:
    """One creator's V2a plan. `posts`: [{post_id, category, subcategory, confidence, recency, row}] (row = vector
    row). Returns {"clusters": [{subcategory, category, rows, weights}], "fallback_categories": [...]}."""
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for p in posts:
        groups[p["subcategory"]].append(p)
    clusters, fallback = [], set()
    for sub in sorted(groups):
        members = groups[sub]
        if len(members) >= min_posts:
            clusters.append({"subcategory": sub, "category": members[0]["category"], "n": len(members),
                             "rows": [m["row"] for m in members],
                             "weights": [m["confidence"] * m["recency"] for m in members]})
        else:
            for m in members:
                if m["category"] in v1_categories:
                    fallback.add(m["category"])
    return {"clusters": clusters, "fallback_categories": sorted(fallback)}


def kmeans_labels(vectors: np.ndarray, k: int, seed: int, n_init: int) -> np.ndarray:
    """k-means labels (k = 1: all zero)."""
    if k <= 1:
        return np.zeros(vectors.shape[0], dtype=np.int64)
    from sklearn.cluster import KMeans

    return KMeans(n_clusters=k, random_state=seed, n_init=n_init).fit_predict(vectors.astype(np.float64))


def merge_small(vectors: np.ndarray, labels: np.ndarray, weights: Sequence[float], min_size: int) -> np.ndarray:
    """Merge the smallest cluster below `min_size` into the nearest other cluster (cosine of weighted centres), until
    every cluster has >= min_size posts or one cluster is left. Labels are renumbered 0..m-1 by first appearance."""
    labels = labels.copy()
    w = np.asarray(weights, dtype=np.float64)
    while True:
        ids = sorted(set(labels.tolist()))
        sizes = {i: int((labels == i).sum()) for i in ids}
        small = [i for i in ids if sizes[i] < min_size]
        if not small or len(ids) == 1:
            break
        target = min(small, key=lambda i: (sizes[i], i))
        centres = {i: weighted_centre(vectors[labels == i], w[labels == i]) for i in ids}
        others = [i for i in ids if i != target]
        nearest = max(others, key=lambda i: (float(centres[target] @ centres[i]), -i))
        labels[labels == target] = nearest
    order = {old: new for new, old in enumerate(dict.fromkeys(labels.tolist()))}
    return np.array([order[x] for x in labels.tolist()], dtype=np.int64)


def v2b(posts: Sequence[Mapping[str, Any]], vectors: np.ndarray, *, min_posts: int, max_k: int, posts_per_k: int,
        seed: int, n_init: int, min_cluster: int, v1_categories: set[str]) -> dict[str, Any]:
    """One creator's V2b plan: {"clusters": [{category, k, n, rows, weights}] (weights = recency),
    "fallback_categories": categories under `min_posts` that have a v1 category cluster}."""
    by_category: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for p in posts:
        by_category[p["category"]].append(p)
    out, fallback = [], []
    for category in sorted(by_category):
        members = sorted(by_category[category], key=lambda m: m["post_id"])
        n = len(members)
        if n < min_posts:
            if category in v1_categories:
                fallback.append(category)
            continue
        k = min(max_k, n // posts_per_k)
        rows = [m["row"] for m in members]
        weights = [m["recency"] for m in members]
        labels = merge_small(vectors[rows], kmeans_labels(vectors[rows], k, seed, n_init), weights, min_cluster)
        for c in range(int(labels.max()) + 1):
            idx = np.flatnonzero(labels == c)
            out.append({"category": category, "k": k, "n": int(idx.size), "rows": [rows[i] for i in idx],
                        "weights": [weights[i] for i in idx]})
    return {"clusters": out, "fallback_categories": fallback}
