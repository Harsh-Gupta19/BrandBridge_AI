"""Deterministic per-category discovery, de-dup quality control and stability."""

from __future__ import annotations

from collections import Counter

import numpy as np
from scipy.optimize import linear_sum_assignment


def normalize(vectors):
    x = np.asarray(vectors, dtype=np.float32)
    norm = np.linalg.norm(x, axis=-1, keepdims=True)
    return np.divide(x, norm, out=np.zeros_like(x), where=norm > 0)


def deduplicate(rows, vectors, fit_provenance):
    groups = {}
    for row in sorted(rows, key=lambda r: r["post_id"]):
        if row["status"] != "completed" or row["vector_index"] is None:
            continue
        if fit_provenance == "public_only" and row["provenance"] != "public_observable":
            continue
        groups.setdefault(row["model_text_hash"], []).append(row)
    keys = sorted(groups)
    representatives = [groups[key][0] for key in keys]
    # Identical model text should yield the same normalized input vector, modulo
    # original batch floating-point effects. Conflicts are surfaced, never merged silently.
    max_difference = 0.0
    for key in keys:
        reference = vectors[groups[key][0]["vector_index"]]
        for row in groups[key][1:]:
            difference = float(np.max(np.abs(reference - vectors[row["vector_index"]])))
            max_difference = max(max_difference, difference)
            if difference > 1e-3:
                raise ValueError("Same model-text hash has conflicting stored vectors")
    x = (
        np.stack([vectors[r["vector_index"]] for r in representatives])
        if representatives
        else np.empty((0, 384), np.float32)
    )
    return representatives, x, groups, max_difference


def quality(labels, representatives, x, config):
    kept = []
    dissolved = []
    for label in sorted(set(labels) - {-1}):
        indices = np.flatnonzero(labels == label)
        members = [representatives[i] for i in indices]
        creators = Counter(r["creator_id"] for r in members)
        synthetic = sum(r["provenance"] == "synthetic" for r in members) / len(members)
        unknown = sum(
            r["provenance"] not in ["synthetic", "public_observable"] for r in members
        ) / len(members)
        centroid = normalize(x[indices].mean(axis=0))
        similarities = x[indices] @ centroid
        entry = {
            "raw_label": int(label),
            "member_indices": indices.tolist(),
            "member_hashes": [r["model_text_hash"] for r in members],
            "size": len(members),
            "n_creators": len(creators),
            "top_creator_share": max(creators.values()) / len(members),
            "synthetic_share": synthetic,
            "unknown_provenance_share": unknown,
            "centroid": centroid,
            "mean_cos": float(similarities.mean()),
            "threshold": max(
                config["topic_floor"], float(np.quantile(similarities, 0.1))
            ),
        }
        reasons = []
        if len(members) < config["min_topic_size"]:
            reasons.append("size_below_30_unique")
        if len(creators) < config["min_creators"]:
            reasons.append("fewer_than_5_creators")
        if entry["top_creator_share"] > config["max_creator_share"]:
            reasons.append("top_creator_share_above_0.40")
        if synthetic > config["max_synthetic_share"]:
            reasons.append("flag_synthetic")
        entry["dissolve_reasons"] = reasons
        (dissolved if reasons else kept).append(entry)
    return kept, dissolved


def hdbscan(reduced, size, config):
    try:
        from sklearn.cluster import HDBSCAN

        engine = "sklearn.cluster.HDBSCAN"
    except ImportError:
        try:
            from hdbscan import HDBSCAN

            engine = "hdbscan.HDBSCAN"
        except ImportError:
            raise RuntimeError(
                "Install scikit-learn>=1.3 or hdbscan in the isolated runtime"
            ) from None
    labels = HDBSCAN(
        min_cluster_size=size,
        min_samples=config["min_samples"],
        cluster_selection_method="eom",
    ).fit_predict(reduced)
    return labels, engine


def reduce_vectors(x, neighbors, seed, config):
    try:
        from umap import UMAP
    except ImportError:
        raise RuntimeError(
            "Install umap-learn==0.5.7 in the isolated Output04 runtime"
        ) from None
    return UMAP(
        n_components=config["umap_dimensions"],
        metric="cosine",
        n_neighbors=neighbors,
        min_dist=config["min_dist"],
        random_state=seed,
        n_jobs=1,
    ).fit_transform(x)


def discover(representatives, x, groups, category_posts, config):
    grid = []
    candidates = {}
    for neighbors in config["neighbors"]:
        if len(x) <= max(neighbors, config["umap_dimensions"] + 1):
            for size in config["min_cluster_sizes"]:
                grid.append(
                    {
                        "n_neighbors": neighbors,
                        "min_cluster_size": size,
                        "admissible": False,
                        "reason": "insufficient_unique_posts",
                        "coverage": 0,
                        "kept_topics": 0,
                    }
                )
            continue
        reduced = reduce_vectors(x, neighbors, config["seed"], config)
        for size in config["min_cluster_sizes"]:
            labels, engine = hdbscan(reduced, size, config)
            kept, dissolved = quality(labels, representatives, x, config)
            covered = {h for topic in kept for h in topic["member_hashes"]}
            # Count original category posts represented by the deduplicated fitted
            # members. Public-only out-of-fit posts remain in the denominator.
            n_covered = sum(len(groups[h]) for h in covered)
            creators = [t["n_creators"] for t in kept]
            median = float(np.median(creators)) if creators else 0.0
            admissible = (
                bool(kept)
                and median >= config["min_median_creators"]
                and len(kept) <= config["max_topics"]
            )
            entry = {
                "n_neighbors": neighbors,
                "min_cluster_size": size,
                "engine": engine,
                "coverage": n_covered / category_posts if category_posts else 0,
                "covered_posts": n_covered,
                "kept_topics": len(kept),
                "dissolved": len(dissolved),
                "dissolved_reasons": dict(
                    Counter(
                        reason for t in dissolved for reason in t["dissolve_reasons"]
                    )
                ),
                "median_creators": median,
                "mean_cos": float(np.mean([t["mean_cos"] for t in kept]))
                if kept
                else 0,
                "noise_unique": int((labels == -1).sum()),
                "admissible": admissible,
                "reason": ""
                if admissible
                else "no_kept_topics_or_grid_diversity_constraint",
                "selected": False,
            }
            grid.append(entry)
            candidates[(neighbors, size)] = (kept, dissolved)
    valid = [g for g in grid if g["admissible"]]
    override = config.get("grid_override")
    if override:
        valid = [
            g
            for g in valid
            if g["n_neighbors"] == override["n_neighbors"]
            and g["min_cluster_size"] == override["min_cluster_size"]
        ]
        if not valid:
            raise ValueError(
                "Explicit grid override does not satisfy the quality/selection constraints"
            )
    if not valid:
        return [], [], grid, None
    chosen = min(
        valid,
        key=lambda g: (
            -g["coverage"],
            -g["mean_cos"],
            g["n_neighbors"],
            g["min_cluster_size"],
        ),
    )
    chosen["selected"] = True
    kept, dissolved = candidates[(chosen["n_neighbors"], chosen["min_cluster_size"])]
    return kept, dissolved, grid, chosen


def match_stability(reference, others):
    scores = np.zeros(len(reference), dtype=float)
    if not reference or not others:
        return scores.tolist()
    matrix = np.array(
        [
            [
                len(set(a["member_hashes"]) & set(b["member_hashes"]))
                / len(set(a["member_hashes"]) | set(b["member_hashes"]))
                for b in others
            ]
            for a in reference
        ]
    )
    left, right = linear_sum_assignment(-matrix)
    for a, b in zip(left, right, strict=True):
        scores[a] = matrix[a, b]
    return scores.tolist()


def stability(kept, representatives, x, selected, config):
    if not kept:
        return []
    per_seed = {}
    for seed in config["stability_seeds"]:
        if seed == config["seed"]:
            continue  # Reference seed is not a fake perfect stability replicate.
        reduced = reduce_vectors(x, selected["n_neighbors"], seed, config)
        labels, _ = hdbscan(reduced, selected["min_cluster_size"], config)
        other, _ = quality(labels, representatives, x, config)
        per_seed[str(seed)] = match_stability(kept, other)
    for i, t in enumerate(kept):
        values = [scores[i] for scores in per_seed.values()]
        t["stability_by_seed"] = {seed: scores[i] for seed, scores in per_seed.items()}
        # Requested best Jaccard; the minimum is retained as a stricter diagnostic.
        t["stability"] = max(values) if values else None
        t["stability_min"] = min(values) if values else None
        t["flags"] = (
            ["unstable"] if t["stability"] is None or t["stability"] < 0.5 else []
        )
    return kept
