"""Content alignment (HY matching): the components, renormalising, the pool rules, the no-posts rule."""

import numpy as np
import pytest

from app.services import content_alignment as ca


def _post(sub=None, fmt=(), intent=None, tags=(), commercial=None, completed=True):
    return ca.PostValues(completed=completed, subcategory=sub, editorial_formats=tuple(fmt),
                         intent=intent, subject_tags=frozenset(tags), commercial_intent=commercial)


def test_post_values_reads_completed_rows_only():
    row = {"status": "COMPLETED", "sublabel": "beauty__makeup",
           "result": {"subcategory_score": 0.8, "editorial_formats": [{"id": "review", "score": 0.6},
                                                                    {"id": "tutorial", "score": 0.7}],
                      "intent": {"id": "inform", "score": 0.9},
                      "subject_tags": [{"id": "lipstick", "score": 0.4}]}}
    p = ca.post_values(row, {"status": "COMPLETED", "label": "organic", "label_score": 0.95})
    assert p.subcategory == ("beauty__makeup", 0.8) and p.intent == ("inform", 0.9)
    assert p.subject_tags == {"lipstick"} and p.commercial_intent == ("organic", 0.95)
    gated = ca.post_values({"status": "GATED", "sublabel": None, "result": {}}, None)
    assert not gated.completed and gated.subcategory is None


def test_evidence_takes_the_top_value_and_counts_commercial_on_any_post():
    posts = [_post(sub=("a", 0.9), fmt=[("review", 0.6), ("tutorial", 0.7)], tags=("t1",),
                   commercial=("brand_sponsored", 0.8)),
             _post(completed=False, commercial=("organic", 0.9)),
             _post(sub=("b", 0.0))]  # confidence 0 does not count
    ev = ca.creator_evidence(posts)
    assert ev["subcategory"] == [("a", 0.9)]
    assert ev["editorial_formats"] == [("tutorial", 0.7)]
    assert ev["subject_tags"] == [{"t1"}]
    assert ev["commercial_intent"] == [("brand_sponsored", 0.8), ("organic", 0.9)]


def test_components_shrink_and_renormalise():
    ev = {"subcategory": [("a", 1.0)] * 10, "editorial_formats": [("review", 1.0)] * 5,
          "intent": [], "subject_tags": [], "commercial_intent": [("organic", 1.0)] * 2}
    fields = {"subcategories": ["a"], "formats_wanted": ["review"], "intents": ["teach"],
              "commercial_intents": ["brand_sponsored"]}
    parts = ca.components(ev, fields, best_post=0.4)
    assert parts["sub"] == 1.0  # 10 posts: no shrinkage
    assert parts["format"] == pytest.approx(0.5 * 1.0 + 0.5 * 0.5)  # 5 posts: e = 0.5
    assert parts["intent"] is None  # no posts with an intent
    assert parts["commercial"] == pytest.approx(0.2 * 0.0 + 0.8 * 0.5)
    assert parts["tags"] is None  # campaign field empty
    expected = (0.30 * 1.0 + 0.25 * 0.4 + 0.15 * 0.75 + 0.10 * 0.4) / (0.30 + 0.25 + 0.15 + 0.10)
    assert ca.combine(parts) == pytest.approx(expected)
    assert ca.combine({k: None for k in ca.COMPONENTS}) is None


def test_best_post_and_pool_percentiles():
    req = np.array([1.0, 0.0])
    vecs = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0], [1.0, 0.2]])
    top3 = sorted([1.0, 0.0, 1 / np.sqrt(2), 1 / np.sqrt(1.04)])[-3:]
    assert ca.best_post_raw(vecs, req) == pytest.approx(np.mean(top3))
    assert ca.best_post_raw(vecs[:2], req) is None  # fewer than 3 posts
    assert ca.pool_percentiles({1: 0.1, 2: 0.2, 3: None, 4: 0.3}) == {1: None, 2: None, 3: None, 4: None}
    pct = ca.pool_percentiles({k: v for k, v in enumerate([0.1, 0.2, 0.2, 0.3, 0.4])})
    assert pct[0] == 0.0 and pct[4] == 1.0 and pct[1] == pct[2] == pytest.approx((1 + 0.5) / 4)


def test_no_posts_take_the_pool_minimum():
    fields = {"subcategories": ["a"]}
    evidence = {"x": {"subcategory": [("a", 1.0)] * 10, "editorial_formats": [], "intent": [],
                      "subject_tags": [], "commercial_intent": []},
                "y": {"subcategory": [("b", 1.0)] * 10, "editorial_formats": [], "intent": [],
                      "subject_tags": [], "commercial_intent": []},
                "z": None}
    out = ca.pool_alignment(evidence, {}, fields, None)
    assert out["x"].value == 1.0 and out["y"].value == 0.0
    assert out["z"].no_posts and out["z"].value == 0.0  # the lowest CA with posts, not 0.5
    alone = ca.pool_alignment({"z": None}, {}, fields, None)
    assert alone["z"].value == 0.5 and alone["z"].no_posts


def test_hy_brand_side():
    assert ca.hy_brand_side(0.5, 1.0, 0.2) == pytest.approx(0.65 * 0.5 + 0.35 * 0.2)
    assert ca.hy_brand_side(0.4, 0.8, 1.0) == pytest.approx(0.65 * 0.5 + 0.35)
