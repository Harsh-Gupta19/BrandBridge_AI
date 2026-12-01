"""Creator taxonomy profiles (plan spec section 5): confidence-weighted shares per creator and dimension. Pure.

`P_d(k)` = creator k's posts whose Output01 row is COMPLETED (not gated) and that have a prediction in dimension d;
`q_p` = that prediction's confidence. `share_d(k, v) = Σ q_p · 1[pred_p = v] / Σ q_p`; with it `n = |P_d(k)|` and the
mean confidence. Commercial intent counts only posts whose prediction is not `organic` (S5); language leaves out
`unclear` posts (S6). Only the dimensions kept at Gate 1 (N05, N06) are built. The last-90-day version uses the posts
published in the 90 days before the snapshot date (posts without a date are left out of the window).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

EXCLUDED_VALUES = {"commercial_intent": {"organic"}, "language": {"unclear"}}


def eligible(post: Mapping[str, Any], dimension: str) -> tuple[str, float] | None:
    """(value, confidence) when the post counts for the dimension, else None."""
    if post["status"] != "COMPLETED" or not post["values"][dimension]:
        return None
    value, score = post["values"][dimension][0]
    if value in EXCLUDED_VALUES.get(dimension, ()) or score is None or score <= 0:
        return None
    return value, float(score)


def profile(posts: Sequence[Mapping[str, Any]], dimension: str) -> dict[str, Any] | None:
    """{shares, n, mean_confidence} of one creator's posts in one dimension (None when n = 0)."""
    weights: dict[str, float] = defaultdict(float)
    scores = []
    for post in posts:
        got = eligible(post, dimension)
        if got is None:
            continue
        weights[got[0]] += got[1]
        scores.append(got[1])
    if not scores:
        return None
    total = sum(weights.values())
    shares = {v: round(w / total, 6) for v, w in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))}
    return {"shares": shares, "n": len(scores), "mean_confidence": round(sum(scores) / len(scores), 6)}


def in_window(published: datetime | None, snapshot: datetime, days: int) -> bool:
    return published is not None and snapshot - timedelta(days=days) <= published <= snapshot


def build(posts_by_creator: Mapping[str, Sequence[str]], posts: Mapping[str, Mapping[str, Any]],
          dates: Mapping[str, datetime | None], dimensions: Sequence[str], snapshot: datetime,
          window_days: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Long rows (creator, window, dimension, value, share, n, mean_confidence) and counts."""
    rows = []
    window_posts: dict[str, int] = {}
    for creator in sorted(posts_by_creator):
        ids = posts_by_creator[creator]
        recent = [p for p in ids if in_window(dates.get(p), snapshot, window_days)]
        window_posts[creator] = sum(posts[p]["status"] == "COMPLETED" for p in recent)
        for window, chosen in (("all", ids), (f"last_{window_days}d", recent)):
            for dimension in dimensions:
                got = profile([posts[p] for p in chosen], dimension)
                if got is None:
                    continue
                for value, share in got["shares"].items():
                    rows.append({"creator_pid": creator, "window": window, "dimension": dimension, "value": value,
                                 "share": share, "n": got["n"], "mean_confidence": got["mean_confidence"]})
    return rows, {"window_completed_posts": window_posts}


def summary(rows: Sequence[Mapping[str, Any]], creators: int, window_posts: Mapping[str, int], min_posts: int,
            window: str) -> dict[str, Any]:
    """Creators with a profile per window and dimension, n distribution, and the window's >= min_posts count."""
    seen: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    for r in rows:
        seen[(r["window"], r["dimension"])][r["creator_pid"]] = r["n"]
    out: dict[str, Any] = {"creators": creators, "profiles": {}}
    for (w, d), ns in sorted(seen.items()):
        values = sorted(ns.values())
        out["profiles"][f"{w}/{d}"] = {"creators": len(ns), "n_median": values[len(values) // 2],
                                        "n_ge_3": sum(v >= 3 for v in values), "n_ge_10": sum(v >= 10 for v in values)}
    out[f"{window}_creators_with_ge_{min_posts}_completed_posts"] = sum(v >= min_posts for v in window_posts.values())
    out[f"{window}_creators_with_any_post"] = sum(v > 0 for v in window_posts.values())
    return out
