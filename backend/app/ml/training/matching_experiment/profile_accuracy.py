"""Profile accuracy (MQ2): predicted creator profiles against gold profiles. Pure functions.

A profile is a production creator summary (`summarise_creator`). Per creator: whether the top niche
(largest category share) matches, and the error of the category, sponsored and language shares
(total variation distance for share maps, absolute difference for the sponsored share).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from statistics import mean
from typing import Any

ERROR_KEYS = ("category_share_error", "sponsored_share_error", "language_share_error")


def top_niche(shares: Mapping[str, float] | None) -> str | None:
    """The category with the largest share (ties broken by id); None when there are no shares."""
    if not shares:
        return None
    return min(shares, key=lambda k: (-shares[k], k))


def total_variation(p: Mapping[str, float] | None, q: Mapping[str, float] | None) -> float | None:
    """Half the L1 distance between two share maps (0 = identical, 1 = disjoint); None if either is empty."""
    if not p or not q:
        return None
    keys = set(p) | set(q)
    return 0.5 * sum(abs(p.get(k, 0.0) - q.get(k, 0.0)) for k in keys)


def absolute_error(a: float | None, b: float | None) -> float | None:
    """|a - b|, or None when either is missing."""
    if a is None or b is None:
        return None
    return abs(a - b)


def profile_errors(gold: Mapping[str, Any], predicted: Mapping[str, Any]) -> dict[str, Any]:
    """Top-niche match and share errors of one predicted profile against its gold profile."""
    gold_top, predicted_top = top_niche(gold.get("category_shares")), top_niche(predicted.get("category_shares"))
    return {"top_niche_match": None if gold_top is None or predicted_top is None else gold_top == predicted_top,
            "category_share_error": total_variation(gold.get("category_shares"), predicted.get("category_shares")),
            "sponsored_share_error": absolute_error(gold.get("sponsored_share"), predicted.get("sponsored_share")),
            "language_share_error": total_variation(gold.get("language_shares"), predicted.get("language_shares"))}


def _mean(values: Iterable[float | None]) -> tuple[float | None, int]:
    kept = [v for v in values if v is not None]
    return (mean(kept) if kept else None), len(kept)


def aggregate(errors: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Means over creators (each metric over the creators where it is defined) and the counts behind them."""
    matches = [e["top_niche_match"] for e in errors if e["top_niche_match"] is not None]
    out: dict[str, Any] = {"creators": len(errors), "top_niche_accuracy": (sum(matches) / len(matches)) if matches else None,
                           "top_niche_n": len(matches)}
    for key in ERROR_KEYS:
        out[key], out[f"{key.removesuffix('_error')}_n"] = _mean(e[key] for e in errors)
    return out


def by_view(errors: Mapping[str, Mapping[str, Any]], views: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """aggregate() per creator view (e.g. in-sample / clean), plus "all"; creators without a view are only in "all"."""
    groups: dict[str, list[Mapping[str, Any]]] = {"all": list(errors.values())}
    for creator, error in errors.items():
        view = views.get(creator)
        if view is not None:
            groups.setdefault(view, []).append(error)
    return {view: aggregate(items) for view, items in sorted(groups.items())}


def same_posts(predictions: Mapping[str, Any], gold_post_ids: Iterable[str]) -> dict[str, Any]:
    """Predictions restricted to the gold-labelled posts, so both profiles are built on identical posts."""
    wanted = set(gold_post_ids)
    return {pid: rows for pid, rows in predictions.items() if pid in wanted}
