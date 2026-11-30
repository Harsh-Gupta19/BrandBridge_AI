"""The pre-registered selection rule (PREREGISTRATION.md) as a pure function, and comparison tables.

A change B over A is adopted only if, on combined validation (all creators): the paired 95 % CI of mutual
NDCG@5 (B - A) excludes 0 (above it); B's point estimate is not lower on either source (v4, v5); and
neither side's NDCG@5 drops significantly (the paired CI of brand or creator NDCG@5 entirely below 0).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.matching_experiment import metrics as mx

SOURCES = {"v4": ("pairs-v4-ai-val",), "v5": ("pairs-v5-ai-val",),
           "combined": ("pairs-v4-ai-val", "pairs-v5-ai-val")}
SIDES = ("ndcg_brand", "ndcg_creator")
STRATIFIED = "stratified"
PRIMARY_SET = "combined"  # the pre-registered main metric; "stratified" is a secondary view (M48)


def per_source(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating], view: str,
               k: int) -> dict[str, dict[str, dict[str, Any]]]:
    """{source set: per-campaign metrics} for one view, plus the source-stratified secondary view (M48):
    within v4 and within v5, averaged per campaign."""
    out = {name: mx.per_campaign(rows, ratings, sources, view, k) for name, sources in SOURCES.items()}
    out[STRATIFIED] = mx.stratified(out, ("v4", "v5"))
    return out


def summary(per: Mapping[str, Mapping[str, dict[str, Any]]], k: int, resamples: int) -> dict[str, Any]:
    """Bootstrap summaries per source set."""
    return {name: mx.summarise(campaigns, k, resamples) for name, campaigns in per.items()}


def differences(a: Mapping[str, Mapping[str, dict[str, Any]]], b: Mapping[str, Mapping[str, dict[str, Any]]],
                resamples: int) -> dict[str, Any]:
    """Paired B - A per source set and NDCG target."""
    return {name: {t: mx.paired(a[name], b[name], t, resamples) for t in ("ndcg_mutual", *SIDES)} for name in a}


def decide(diff: Mapping[str, Any], sum_a: Mapping[str, Any], sum_b: Mapping[str, Any],
           main: str = "combined") -> dict[str, Any]:
    """Apply the selection rule to the all-creator view with `main` as the metric's source set ("combined" as
    pre-registered; "stratified" only as a secondary view, M48); returns each condition and the verdict."""
    low = diff[main]["ndcg_mutual"]["ci95"][0]
    ci_excludes_zero = low is not None and low > 0
    not_lower = {s: (sum_b[s]["ndcg_mutual"]["mean"] or 0) >= (sum_a[s]["ndcg_mutual"]["mean"] or 0)
                 for s in ("v4", "v5")}
    side_drop = {t: (diff[main][t]["ci95"][1] is not None and diff[main][t]["ci95"][1] < 0) for t in SIDES}
    adopt = ci_excludes_zero and all(not_lower.values()) and not any(side_drop.values())
    return {"main": main, "mutual_ci_above_zero": ci_excludes_zero, "not_lower_per_source": not_lower,
            "significant_side_drop": side_drop, "adopt": adopt}
