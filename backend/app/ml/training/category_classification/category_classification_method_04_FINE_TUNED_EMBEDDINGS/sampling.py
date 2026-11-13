"""Deterministic bounded-memory Train-only triplets; no semantic mining."""

from collections import Counter
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.category_classification.config import digest
from app.ml.training.category_classification.dataset import template_key


def sample_triplets(
    train: pd.DataFrame, seed: int, epoch: int
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Try every anchor once, uniformly select valid partners without replacement scans.

    Candidate permutations are consumed lazily via random rejection, then an exact
    filtered fallback. This avoids exhaustive pairs and never relaxes constraints.
    Rejection counts count attempted candidate checks, not all prohibited pairs.
    """
    if train.empty or not train.split.eq("Train").all() or not train.creator_role.eq("pool").all():
        raise ValueError("Triplet sampling accepts eligible pool Train records only")
    if "included" in train and not train.included.all():
        raise ValueError("Excluded records cannot enter triplet training")
    if train.post_id.duplicated().any():
        raise ValueError("Duplicate post IDs")
    rows = train.sort_values("post_id").reset_index(drop=True).copy()
    if rows[["group_id", "identity_group", "creator_id"]].isna().any().any():
        raise ValueError("Missing independent identity information")
    exact = rows.processed_caption.map(digest).to_numpy()
    template = rows.processed_caption.map(template_key).map(digest).to_numpy()
    groups = [rows[key].to_numpy() for key in ["group_id", "identity_group", "creator_id"]]
    labels = rows.category.to_numpy()
    rng = np.random.default_rng(np.random.SeedSequence([seed, epoch]))
    category_indices = {c: np.flatnonzero(labels == c) for c in sorted(set(labels))}
    all_indices = np.arange(len(rows))
    rejected: Counter = Counter()

    def valid(candidate: int, references: list[int]) -> bool:
        for ref in references:
            for name, condition in [
                ("same_post", candidate == ref),
                ("same_creator_or_identity_group", any(g[candidate] == g[ref] for g in groups)),
                ("exact_duplicate", exact[candidate] == exact[ref]),
                ("template_duplicate", template[candidate] == template[ref]),
            ]:
                if condition:
                    rejected[name] += 1
                    return False
        return True

    def choose(pool: np.ndarray, refs: list[int]) -> int | None:
        # Uniform iid rejection conditional on validity; uniform exact fallback.
        for _ in range(min(32, len(pool))):
            candidate = int(pool[rng.integers(len(pool))])
            if valid(candidate, refs):
                return candidate
        mask = np.ones(len(pool), dtype=bool)
        for ref in refs:
            mask &= pool != ref
            mask &= exact[pool] != exact[ref]
            mask &= template[pool] != template[ref]
            for group in groups:
                mask &= group[pool] != group[ref]
        choices = pool[mask]
        rejected["exact_fallback_scans"] += 1
        return int(choices[rng.integers(len(choices))]) if len(choices) else None

    triplets, outcomes = [], []
    for anchor in rng.permutation(len(rows)):
        a = int(anchor)
        positive = choose(category_indices[labels[a]], [a])
        negative = None
        if positive is not None:
            negative = choose(all_indices[labels != labels[a]], [a, positive])
        reason = (
            "valid"
            if negative is not None
            else ("no_valid_positive" if positive is None else "no_valid_negative")
        )
        outcomes.append(
            {
                "post_id": rows.post_id.iloc[a],
                "category": labels[a],
                "data_provenance": rows.data_provenance.iloc[a],
                "group_id": rows.group_id.iloc[a],
                "status": reason,
            }
        )
        if negative is not None:
            triplets.append(
                {
                    "anchor_id": rows.post_id.iloc[a],
                    "positive_id": rows.post_id.iloc[positive],
                    "negative_id": rows.post_id.iloc[negative],
                    "anchor_provenance": rows.data_provenance.iloc[a],
                    "positive_provenance": rows.data_provenance.iloc[positive],
                    "negative_provenance": rows.data_provenance.iloc[negative],
                }
            )
    manifest = pd.DataFrame(
        triplets,
        columns=[
            "anchor_id",
            "positive_id",
            "negative_id",
            "anchor_provenance",
            "positive_provenance",
            "negative_provenance",
        ],
    )
    outcomes = pd.DataFrame(outcomes)
    used = set(manifest[["anchor_id", "positive_id", "negative_id"]].to_numpy().ravel())
    used_rows = rows[rows.post_id.isin(used)]
    return (
        manifest,
        outcomes,
        {
            "seed": seed,
            "epoch": epoch,
            "attempted_anchors": len(rows),
            "valid_triplets": len(manifest),
            "skipped_anchors": len(rows) - len(manifest),
            "valid_fraction": len(manifest) / len(rows),
            "manifest_identity": digest(manifest.to_dict("records")),
            "unique_posts_used": len(used),
            "independent_groups_used": used_rows.group_id.nunique(),
            "rejections": dict(rejected),
            "categories_without_valid_anchors": sorted(
                set(labels) - set(outcomes.loc[outcomes.status.eq("valid"), "category"])
            ),
            "provenance_combinations": manifest.groupby(
                ["anchor_provenance", "positive_provenance", "negative_provenance"]
            )
            .size()
            .rename("triplets")
            .reset_index()
            .to_dict("records"),
            "sampling_policy": "one attempted anchor per Train caption; no replacement anchors or balancing; epoch-specific seed; uniform valid partners",
            "limitations": [
                "Same-category captions may be semantically heterogeneous; different categories may overlap.",
                "Heuristic template checks do not establish semantic independence.",
                "Synthetic labels/templates and rare categories limit interpretation.",
                "Skipped anchors remain in the full classifier dataset.",
            ],
        },
    )
