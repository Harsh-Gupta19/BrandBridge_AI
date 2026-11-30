"""Ranking metrics on the feature cache, per label source and creator view, with campaign bootstrap. Pure.

Ranking follows the harness (`matching_evaluation.rank`): excluded pairs last, then pairs below the
creator gate, then by score (missing last), ties by creator id order. Metrics reuse
`app.ml.evaluation.metrics`: NDCG@k for brand, creator and mutual (the lower side rating) ratings,
mismatch@k, exposure@k by follower band; plus coverage and the gate pass rate. A campaign whose ratings
have no gain for a target is left out of that NDCG and counted. CIs come from resampling campaigns;
differences between two configurations are paired on the same resamples.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.ml.evaluation import metrics as m

VIEWS = ("all", "in_sample", "clean")
TARGETS = ("ndcg_brand", "ndcg_creator", "ndcg_mutual", "mismatch")


@dataclass(frozen=True)
class Rating:
    """The ratings of one labelled pair."""

    brand: float
    creator: float

    @property
    def mutual(self) -> float:
        """The lower of the two side ratings."""
        return min(self.brand, self.creator)


def rank_key(row: Mapping[str, Any], *, score: str = "sr", gate: bool = True, rules: bool = True) -> tuple:
    """The harness order: excluded last, below-gate after passing, missing score last, high first, tie order."""
    excluded = rules and not row["scored"]
    below = gate and row["scored"] and row.get("gate_pass") is False
    value = row.get(score) if row["scored"] else None
    return (excluded, below, value is None, -(value or 0.0), row["tie_order"])


def in_view(row: Mapping[str, Any], view: str) -> bool:
    """Whether the row's creator belongs to the view (all / in_sample / clean)."""
    return view == "all" or row["view"] == view


def labelled_rows(rows: Sequence[Mapping[str, Any]], sources: Sequence[str],
                  ratings: Mapping[tuple[str, str, str], Rating], view: str) -> dict[str, list[tuple[Mapping, Rating]]]:
    """campaign -> [(row, rating)] for the rows labelled by one of the sources, in the view."""
    out: dict[str, list[tuple[Mapping, Rating]]] = defaultdict(list)
    for row in rows:
        if not in_view(row, view):
            continue
        for source in (row["label_sources"] or "").split(";"):
            rating = ratings.get((row["campaign_id"], row["creator_pid"], source))
            if source in sources and rating is not None:
                out[row["campaign_id"]].append((row, rating))
    return out


def campaign_metrics(items: Sequence[tuple[Mapping[str, Any], Rating]], k: int, **rank: Any) -> dict[str, Any]:
    """NDCG@k (brand / creator / mutual), mismatch@k and the follower bands of the ranked list."""
    ranked = sorted(items, key=lambda it: rank_key(it[0], **rank))
    brand = [r.brand for _, r in ranked]
    creator = [r.creator for _, r in ranked]
    return {"ndcg_brand": m.ndcg_at_k(brand, k), "ndcg_creator": m.ndcg_at_k(creator, k),
            "ndcg_mutual": m.ndcg_at_k([r.mutual for _, r in ranked], k),
            "mismatch": m.mismatch_at_k(brand, creator, k),
            "bands": [m.follower_band(row["followers"]) for row, _ in ranked]}


def per_campaign(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], Rating],
                 sources: Sequence[str], view: str, k: int, **rank: Any) -> dict[str, dict[str, Any]]:
    """Per campaign metrics for one source set and view."""
    return {c: campaign_metrics(items, k, **rank)
            for c, items in sorted(labelled_rows(rows, sources, ratings, view).items())}


def side_summary(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], Rating],
                 sources: Sequence[str], view: str) -> dict[str, Any]:
    """Coverage and gate pass rate over the labelled pairs of the source set and view."""
    items = [row for group in labelled_rows(rows, sources, ratings, view).values() for row, _ in group]
    scored = [r for r in items if r["scored"]]

    def mean(values: Sequence[float]) -> float | None:
        return round(math.fsum(values) / len(values), 4) if values else None

    return {"pairs": len(items), "scored_share": round(len(scored) / len(items), 4) if items else None,
            "mean_brand_evidence": mean([r["coverage_brand"] for r in scored]),
            "mean_creator_evidence": mean([r["coverage_creator"] for r in scored]),
            "gate_pass_rate": mean([1.0 if r["gate_pass"] else 0.0 for r in scored])}


def summarise(campaigns: Mapping[str, Mapping[str, Any]], k: int, resamples: int) -> dict[str, Any]:
    """Bootstrap mean and CI per target, campaigns without a positive counted, exposure@k."""
    out: dict[str, Any] = {"campaigns": len(campaigns)}
    for target in TARGETS:
        values = {c: v[target] for c, v in campaigns.items()}
        out[target] = m.bootstrap(values, resamples=resamples).as_dict()
        out[f"{target}_undefined"] = sum(v is None for v in values.values())
    out["exposure"] = m.exposure([v["bands"] for v in campaigns.values()], k)
    return out


def evaluate(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], Rating],
             source_sets: Mapping[str, Sequence[str]], *, k: int, resamples: int, **rank: Any) -> dict[str, Any]:
    """{source set: {view: summary + coverage}} over the given source sets (e.g. v4, v5, combined)."""
    report: dict[str, Any] = {}
    for name, sources in source_sets.items():
        report[name] = {}
        for view in VIEWS:
            campaigns = per_campaign(rows, ratings, sources, view, k, **rank)
            report[name][view] = summarise(campaigns, k, resamples) | side_summary(rows, ratings, sources, view)
    return report


def paired(a: Mapping[str, Mapping[str, Any]], b: Mapping[str, Mapping[str, Any]], target: str,
           resamples: int) -> dict[str, Any]:
    """Mean of b - a for one target over the campaigns where both are defined, paired bootstrap CI."""
    return m.paired_difference({c: v[target] for c, v in a.items()}, {c: v[target] for c, v in b.items()},
                               resamples=resamples).as_dict()


def tie_aware_ndcg(scores: Sequence[float], gains: Sequence[float], k: int) -> float | None:
    """Expected NDCG@k of gains ranked by scores (high first) when tied scores are ordered at random:
    each item in a tied group gets the mean discount of the group's positions (McSherry & Najork, 2008).
    None when the gains have no positive value."""
    ideal = m.dcg(sorted(gains, reverse=True), k)
    if ideal <= 0:
        return None
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    total, position = 0.0, 0
    while position < len(order):
        group = [i for i in order[position:] if scores[i] == scores[order[position]]]
        positions = range(position, position + len(group))
        discount = math.fsum(1 / math.log2(p + 2) for p in positions if p < k) / len(group)
        total += discount * math.fsum(2.0 ** gains[i] - 1.0 for i in group)
        position += len(group)
    return total / ideal


def random_per_campaign(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], Rating],
                        sources: Sequence[str], view: str, k: int) -> dict[str, dict[str, Any]]:
    """Expected NDCG@k of a random order of each campaign's labelled pairs (the harness's random baseline)."""
    out = {}
    for campaign, items in sorted(labelled_rows(rows, sources, ratings, view).items()):
        b, c = [r.brand for _, r in items], [r.creator for _, r in items]
        out[campaign] = {"ndcg_brand": m.random_ndcg_at_k(b, k), "ndcg_creator": m.random_ndcg_at_k(c, k),
                         "ndcg_mutual": m.random_ndcg_at_k([min(x, y) for x, y in zip(b, c, strict=True)], k)}
    return out


def stratified(per_source: Mapping[str, Mapping[str, Mapping[str, Any]]], sources: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Source-stratified per-campaign metrics (M48, a secondary view): for each campaign, each target's value within each source
    (its own ranked list), averaged with equal weight over the sources where it is defined."""
    campaigns = sorted({c for s in sources for c in per_source.get(s, {})})
    out: dict[str, dict[str, Any]] = {}
    for c in campaigns:
        row: dict[str, Any] = {"bands": []}
        for target in TARGETS:
            values = [per_source[s][c][target] for s in sources
                      if c in per_source.get(s, {}) and per_source[s][c][target] is not None]
            row[target] = math.fsum(values) / len(values) if values else None
        out[c] = row
    return out
