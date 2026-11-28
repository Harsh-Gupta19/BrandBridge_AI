"""Engagement per content cluster (design §6.5): the per-post rate, medians and lift on a fixture,
null below 3 posts with counts, and ContentClusterService.rebuild storing it without changing
which post is in which area.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.ml.content.engagement import (
    PostCounts,
    cluster_engagement,
    median_er,
    post_er,
    same_figures,
)
from app.models.creator_content_cluster import CreatorContentCluster
from app.models.creator_content_item import CreatorContentItem
from app.models.social_metric_snapshot import SocialMetricSnapshot
from tests.unit import test_content_intelligence_cli as cli_tests

db = cli_tests.db
NOW = datetime(2026, 11, 25, tzinfo=UTC)


def yt(views, likes=0, comments=0, shares=0) -> PostCounts:
    return PostCounts("YOUTUBE", views, likes, comments, shares)


def test_post_engagement_rate_per_platform():
    assert post_er(yt(1000, 80, 15, 5)) == pytest.approx(0.1)
    # Instagram without views: likes + comments over followers at the snapshot (no shares)
    assert post_er(PostCounts("INSTAGRAM", None, 90, 10, 50, followers=2000)) == pytest.approx(0.05)
    # Instagram with views uses views
    assert post_er(PostCounts("INSTAGRAM", 500, 40, 10, 0, followers=2000)) == pytest.approx(0.1)
    # nothing to divide by, or no counts at all: no rate
    assert post_er(PostCounts("INSTAGRAM", None, 90, 10)) is None
    assert post_er(PostCounts("YOUTUBE", None, 90, 10, followers=2000)) is None
    assert post_er(PostCounts("YOUTUBE", 1000)) is None
    assert post_er(yt(1000, 0, 0, 0)) == 0.0


def test_medians_lift_and_per_platform():
    posts = [yt(1000, 100), yt(2000, 100), yt(4000, 800),  # rates 0.10, 0.05, 0.20
             PostCounts("INSTAGRAM", None, 30, 10, followers=1000),  # 0.04
             PostCounts("YOUTUBE", None, None, None)]  # no counts: not counted
    figures = cluster_engagement(posts, creator_median_er=0.05, computed_at=NOW)
    assert figures["posts_with_counts"] == 4
    assert figures["median_er"] == pytest.approx(0.075)  # median of 0.04, 0.05, 0.10, 0.20
    assert figures["median_views"] == 2000
    assert figures["creator_median_er"] == 0.05 and figures["lift"] == pytest.approx(1.5)
    assert figures["computed_at"] == NOW.isoformat()
    assert figures["per_platform"] == {
        "INSTAGRAM": {"posts_with_counts": 1, "median_views": None, "median_er": 0.04},
        "YOUTUBE": {"posts_with_counts": 3, "median_views": 2000.0, "median_er": 0.1},
    }
    assert median_er(posts) == pytest.approx(0.075)


def test_null_below_three_posts_with_counts_and_no_lift_without_her_median():
    two = [yt(1000, 100), yt(2000, 100), PostCounts("YOUTUBE", None, None, None)]
    assert cluster_engagement(two, 0.05, NOW) is None
    assert cluster_engagement([], 0.05, NOW) is None
    three = [yt(1000, 100), yt(2000, 100), yt(4000, 400)]
    assert cluster_engagement(three, None, NOW)["lift"] is None
    assert cluster_engagement(three, 0.0, NOW)["lift"] is None
    assert median_er([]) is None


def test_same_figures_ignores_the_timestamp():
    three = [yt(1000, 100), yt(2000, 100), yt(4000, 400)]
    a = cluster_engagement(three, 0.1, NOW)
    b = cluster_engagement(three, 0.1, NOW.replace(year=2027))
    assert a != b and same_figures(a, b) and same_figures(None, None)
    assert not same_figures(a, None)
    assert not same_figures(a, cluster_engagement(three, 0.2, NOW))


def test_rebuild_stores_engagement_and_keeps_the_areas(db):
    captions = ["Paneer tikka at home"] * 7 + ["Morning yoga flow"] * 4
    models, profile, _ = cli_tests.analysed(db, captions)
    items = list(db.scalars(select(CreatorContentItem).where(
        CreatorContentItem.creator_id == profile.id)))
    account_id = items[0].social_account_id
    db.add(SocialMetricSnapshot(social_account_id=account_id, captured_at=NOW, followers=10_000,
                                data_provenance="CREATOR_PROVIDED"))
    for item in items:
        food = item.caption.startswith("Paneer")
        item.view_count = None  # Instagram without views: (likes + comments) / followers
        item.like_count, item.comment_count = (800, 200) if food else (150, 50)
    db.commit()
    d, _ = cli_tests.deps(db)
    cli_tests.cli.main(["worker", "--store-vectors"], d)
    ids = [str(m.id) for m in models.values()]
    args = ["build-clusters", "--role", "passage", "--all", "--model-ids", *ids]
    assert cli_tests.cli.main(args, d)["creators"] == {"rebuilt": 1}

    def clusters():
        db.expire_all()
        return {c.label: c for c in db.scalars(select(CreatorContentCluster).where(
            CreatorContentCluster.creator_id == profile.id, CreatorContentCluster.is_current))}

    built = clusters()
    assert {label: c.item_count for label, c in built.items()} == {
        "food_and_cooking": 7, "health_and_wellness": 4}
    food, yoga = built["food_and_cooking"].engagement, built["health_and_wellness"].engagement
    # her own median over all 11 posts is a food post: 0.10
    assert (food["posts_with_counts"], food["median_er"], food["lift"]) == (7, 0.1, 1.0)
    assert (yoga["posts_with_counts"], yoga["median_er"], yoga["lift"]) == (4, 0.02, 0.2)
    assert food["creator_median_er"] == 0.1 and food["median_views"] is None
    assert food["per_platform"]["INSTAGRAM"]["posts_with_counts"] == 7

    # the same posts with new counts: areas unchanged, only the figures are refreshed
    for item in items:
        if item.caption.startswith("Morning"):
            item.like_count, item.comment_count = 1500, 500
    db.commit()
    again = cli_tests.cli.main(args, d)
    assert again["creators"] == {"unchanged": 1}
    refreshed = clusters()
    assert {c.id for c in refreshed.values()} == {c.id for c in built.values()}
    assert refreshed["health_and_wellness"].engagement["median_er"] == 0.2
    assert refreshed["health_and_wellness"].engagement["lift"] == 2.0

    # fewer than 3 posts with counts in an area: null
    for item in items:
        if item.caption.startswith("Morning"):
            item.like_count = item.comment_count = None
    db.commit()
    cli_tests.cli.main(args, d)
    assert clusters()["health_and_wellness"].engagement is None
    assert clusters()["food_and_cooking"].engagement["posts_with_counts"] == 7
