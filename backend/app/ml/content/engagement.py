"""Engagement of the posts in one content area (Matching v3.1 design §6.5). Pure: no database.

Per post, per platform:
- views available: ER = (likes + comments + shares) / views;
- Instagram without views: ER = (likes + comments) / followers at the snapshot.
Medians only; None when fewer than MIN_POSTS posts have counts.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Any

MIN_POSTS = 3


@dataclass(frozen=True)
class PostCounts:
    platform: str | None
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    followers: int | None = None  # of the post's account, at its newest snapshot


def post_er(post: PostCounts) -> float | None:
    """The post's engagement rate, or None when the platform shares no usable counts."""
    if post.likes is None and post.comments is None and post.shares is None:
        return None
    likes, comments, shares = post.likes or 0, post.comments or 0, post.shares or 0
    if post.views:
        return (likes + comments + shares) / post.views
    if (post.platform or "").upper() == "INSTAGRAM" and post.followers:
        return (likes + comments) / post.followers
    return None


def median_er(posts: Sequence[PostCounts]) -> float | None:
    rates = [r for r in map(post_er, posts) if r is not None]
    return float(median(rates)) if rates else None


def _figures(posts: Sequence[PostCounts]) -> dict[str, Any]:
    rates = [r for r in map(post_er, posts) if r is not None]
    views = [p.views for p in posts if p.views]
    return {
        "posts_with_counts": len(rates),
        "median_views": float(median(views)) if views else None,
        "median_er": round(float(median(rates)), 6) if rates else None,
    }


def cluster_engagement(posts: Sequence[PostCounts], creator_median_er: float | None,
                       computed_at: datetime) -> dict[str, Any] | None:
    """creator_content_clusters.engagement for one cluster's posts; None below MIN_POSTS."""
    figures = _figures(posts)
    if figures["posts_with_counts"] < MIN_POSTS:
        return None
    lift = None
    if creator_median_er and creator_median_er > 0:
        lift = round(figures["median_er"] / creator_median_er, 4)
    platforms = sorted({(p.platform or "").upper() for p in posts if post_er(p) is not None})
    return {
        **figures,
        "creator_median_er": round(creator_median_er, 6) if creator_median_er is not None else None,
        "lift": lift,
        "per_platform": {
            name: _figures([p for p in posts if (p.platform or "").upper() == name])
            for name in platforms
        },
        "computed_at": computed_at.isoformat(),
    }


def same_figures(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    """Equal apart from ``computed_at`` (so an unchanged cluster is not rewritten)."""
    strip = lambda d: None if d is None else {k: v for k, v in d.items() if k != "computed_at"}  # noqa: E731
    return strip(a) == strip(b)
