"""The creator's own category / topic edits on top of the model summary (human_edits.py)."""

import pytest

from app.ml.content.human_edits import ADDED_SHARE, apply_edits, effective_summary

SUMMARY = {
    "category_shares": {"food": 0.95, "travel": 0.05},
    "content_areas": ["food"],
    "top_subject_tags": [{"id": "pasta", "share": 0.6}, {"id": "beach", "share": 0.05}],
    "model_versions": {"OUTPUT01": "x"},
}


def edits(**kw):
    return {"added_categories": [], "removed_categories": [], **kw}


def test_no_edits_keeps_the_model_summary():
    out = apply_edits(SUMMARY, edits())
    assert out["category_shares"] == {"food": 0.95, "travel": 0.05}
    assert out["content_areas"] == ["food"] and out["human_edited"] is False
    assert out["category_sources"] == {"food": "model", "travel": "model"}


def test_an_added_category_gets_a_small_share_and_the_rest_keep_their_proportions():
    out = apply_edits(SUMMARY, edits(added_categories=["education"]))
    assert out["category_shares"] == {"food": 0.9025, "travel": 0.0475, "education": ADDED_SHARE}
    assert sum(out["category_shares"].values()) == pytest.approx(1.0)
    assert out["content_areas"] == ["food", "education"]
    assert out["category_sources"]["education"] == "creator" and out["human_edited"] is True


def test_two_added_categories_take_five_percent_each():
    out = apply_edits(SUMMARY, edits(added_categories=["education", "music"]))
    assert out["category_shares"]["education"] == out["category_shares"]["music"] == 0.05
    assert out["category_shares"]["food"] == pytest.approx(0.855)
    assert sum(out["category_shares"].values()) == pytest.approx(1.0)


def test_a_removed_category_leaves_and_the_rest_rebalance_to_100():
    out = apply_edits(SUMMARY, edits(removed_categories=["travel"]))
    assert out["category_shares"] == {"food": 1.0}
    out = apply_edits(SUMMARY, edits(removed_categories=["food"]))
    assert out["category_shares"] == {"travel": 1.0} and out["content_areas"] == []
    assert out["removed_categories"] == ["food"]


def test_adding_a_category_the_models_found_keeps_its_share_and_makes_it_an_area():
    out = apply_edits(SUMMARY, edits(added_categories=["travel"]))
    assert out["category_shares"] == {"food": 0.95, "travel": 0.05}
    assert out["content_areas"] == ["food", "travel"]
    assert out["category_sources"]["travel"] == "model"


def test_when_everything_is_removed_the_added_categories_share_the_graph():
    out = apply_edits(SUMMARY, edits(removed_categories=["food", "travel"],
                                     added_categories=["education", "music"]))
    assert out["category_shares"] == {"education": 0.5, "music": 0.5}


def test_new_posts_rebalance_with_the_edits_still_applied():
    # 95 / 5 before; a sync adds education posts: the model now measures 10 % education.
    synced = {**SUMMARY, "category_shares": {"food": 0.855, "travel": 0.045, "education": 0.10}}
    out = apply_edits(synced, edits(added_categories=["education"], removed_categories=["travel"]))
    assert out["category_shares"]["education"] == pytest.approx(0.1047, abs=1e-4)  # measured now
    assert out["category_sources"]["education"] == "model"
    assert sum(out["category_shares"].values()) == pytest.approx(1.0, abs=1e-3)


def test_topics_pass_through_unchanged():
    out = apply_edits(SUMMARY, edits(removed_categories=["travel"]))
    assert out["top_subject_tags"] == SUMMARY["top_subject_tags"]


def test_the_stored_summary_is_never_changed():
    stored = {"output01": {**SUMMARY}, "human_edits": edits(removed_categories=["food"])}
    effective_summary(stored)
    assert stored["output01"]["category_shares"] == {"food": 0.95, "travel": 0.05}
    assert effective_summary({}) is None
