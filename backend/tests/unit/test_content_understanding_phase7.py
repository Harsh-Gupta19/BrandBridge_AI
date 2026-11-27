"""Phase 7: creator profile methods, metrics and the summary schema."""

import numpy as np
import pytest

from app.ml.training.content_understanding.experiments.phase7 import profiles as PR
from app.ml.training.content_understanding.experiments.phase7.schema import CreatorProfileSummaryV2


def _posts():
    probs = np.array([[0.7, 0.3], [0.6, 0.4], [0.2, 0.8], [0.9, 0.1]])
    return PR.Posts(
        labels=["food_and_cooking", "travel"],
        creator=np.array(["a", "a", "a", "b"]),
        probs=probs,
        gold=np.array([0, 1, 1, 0]),
        prose_weight=np.array([1.0, 0.5, 0.5, 1.0]),
        age_days=np.array([0.0, 180.0, 360.0, 0.0]),
        abstain=np.array([False, True, False, False]),
    )


def test_methods_weight_posts_as_documented():
    p = _posts()
    s1 = PR.shares(*PR.post_weights(p, "M1", None), p.creator)
    assert s1.loc["a"].tolist() == pytest.approx([2 / 3, 1 / 3])  # argmax counts
    s2 = PR.shares(*PR.post_weights(p, "M2", None), p.creator)
    assert s2.loc["a"].tolist() == pytest.approx([1.5 / 3, 1.5 / 3])
    mat, w3 = PR.post_weights(p, "M3", 180)
    assert w3.tolist() == pytest.approx([1.0, 0.25, 0.125, 1.0])  # 1/n x 0.5 ** (age / H)
    _, w4 = PR.post_weights(p, "M4", 180)
    assert w4[1] == 0.0  # the abstaining post is dropped


def test_areas_follow_the_production_rule():
    labels = ["food_and_cooking", "travel", "unclear", "fashion"]
    row = np.array([0.6, 0.3, 0.05, 0.05])
    assert PR.areas(row, n_posts=20, labels=labels) == {"food_and_cooking", "travel"}
    assert PR.areas(row, n_posts=5, labels=labels) == {"food_and_cooking"}  # 0.3 x 5 < 3 posts


def test_divergence_jaccard_and_kappa():
    assert PR.js(np.array([1.0, 0.0]), np.array([1.0, 0.0])) == pytest.approx(0.0)
    assert PR.js(np.array([1.0, 0.0]), np.array([0.0, 1.0])) == pytest.approx(1.0)
    assert PR.jaccard({"a"}, {"a", "b"}) == 0.5 and PR.jaccard(set(), set()) == 1.0
    assert PR.kappa(np.array([1, 0, 1, 0]), np.array([1, 0, 1, 0])) == pytest.approx(1.0)


def test_summary_schema_round_trips():
    s = CreatorProfileSummaryV2(
        category_shares={"food_and_cooking": 0.7, "travel": 0.3},
        content_areas=["food_and_cooking", "travel"],
        language_shares={"english": 1.0},
        commercial_shares={"organic": 0.9, "brand_sponsored": 0.1},
        sponsored_share=0.1,
        sufficient_support=True,
        method="M2",
        posts=20,
        effective_posts=20.0,
        primary_niche={"id": "food_and_cooking", "share": 0.7, "margin": 0.4},
        languages=["english"],
        sponsored_heavy=False,
    )
    assert CreatorProfileSummaryV2.model_validate_json(s.model_dump_json()) == s
