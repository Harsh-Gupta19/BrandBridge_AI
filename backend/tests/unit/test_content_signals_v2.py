"""Pure logic: label resolution, creator summary, cluster planning, crosswalk and scoring."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core import content_policy as policy
from app.ml.content.crosswalk import load_crosswalk
from app.ml.content.signals import (
    Prediction,
    input_digest,
    plan_clusters,
    resolve_item,
    summarise_creator,
)
from app.ml.inference.reciprocal import (
    BrandSideInputs,
    ClusterHit,
    CreatorSideInputs,
    brand_side,
    creator_side,
    passes_creator_gate,
    reciprocal,
    semantic_fit,
)

NOW = datetime(2026, 11, 22, tzinfo=UTC)
FOOD = "food_and_cooking"
FIT = "health_and_fitness"


def out01(category=FOOD, sub="food_and_cooking__recipes", score=0.9, status="COMPLETED",
          tags=("millets",), h="h1"):
    return Prediction(
        id=uuid4(), output_type="OUTPUT01", status=status, label=category, score=score,
        sublabel=sub, input_hash=h, result={
            "subject_tags": [{"id": t, "score": 0.8} for t in tags],
            "editorial_formats": [{"id": "tutorial", "score": 0.7}],
            "intent": {"id": "teach", "score": 0.6},
        })


def test_human_label_applies_only_to_the_same_caption_revision():
    same = resolve_item(uuid4(), [out01(h="h1")], {("SUBCATEGORY", "h1"): "x__breakfast"})
    other = resolve_item(uuid4(), [out01(h="h2")], {("SUBCATEGORY", "h1"): "x__breakfast"})
    assert same.subcategory == "x__breakfast" and same.sources["subcategory"] == "HUMAN"
    assert other.subcategory == "food_and_cooking__recipes"
    assert same.subject_tags == ("millets",) and same.intent == "teach"
    assert same.editorial_formats == ("tutorial",)


def test_gated_caption_can_be_labelled_by_a_person_but_unclear_never_counts():
    gated = out01(category="unclear", sub=None, score=None, status="GATED")
    item = resolve_item(uuid4(), [gated], {("CATEGORY", "h1"): FIT})
    assert (item.status, item.category, item.confidence) == ("COMPLETED", FIT, 1.0)
    assert resolve_item(uuid4(), [gated]).category is None


def test_language_and_commercial_intent_come_from_their_own_rows():
    lang = Prediction(None, "LANGUAGE", "COMPLETED", "hinglish", 0.8, "Latin", input_hash="h1")
    ci = Prediction(None, "COMMERCIAL_INTENT", "COMPLETED", "brand_sponsored", 0.9,
                    result={"sponsored_candidate": "SPONSORED"}, input_hash="h1")
    item = resolve_item(uuid4(), [out01(), lang, ci])
    assert (item.language_group, item.script) == ("hinglish", "Latin")
    assert (item.commercial_intent, item.sponsored_candidate) == ("brand_sponsored", "SPONSORED")


def corpus(food=7, fit=3, gated=2):
    items = [resolve_item(uuid4(), [out01()]) for _ in range(food)]
    items += [resolve_item(uuid4(), [out01(FIT, "health_and_fitness__yoga", 0.7, tags=("yoga",))])
              for _ in range(fit)]
    items += [resolve_item(uuid4(), [out01("unclear", None, None, "GATED")])
              for _ in range(gated)]
    return items


def test_summary_and_clusters_share_one_content_area_rule():
    items = corpus()
    digest = input_digest(items, [uuid4()], {})
    summary = summarise_creator(items, computed_at=NOW, model_versions={"OUTPUT01": None},
                                digest=digest)
    plans = plan_clusters(items)
    assert summary["posts"] == {"total": 12, "completed": 10, "gated": 2, "failed": 0,
                                "pending": 0}
    assert summary["category_shares"] == {FOOD: 0.7, FIT: 0.3}
    assert summary["content_areas"] == [p.label for p in plans] == [FOOD, FIT]
    assert summary["sufficient_support"] is True
    assert summary["policy_version"] == policy.POLICY_VERSION
    assert plans[1].top_tag_ids == ("yoga",) and len(plans[0].exemplar_item_ids) == 3
    assert plan_clusters(corpus(food=6, fit=3)) == []
    assert [p.label for p in plan_clusters(corpus(food=18, fit=2))] == [FOOD]


def test_digest_changes_with_labels_models_and_posts():
    items = corpus()
    model = uuid4()
    base = input_digest(items, [model], {})
    item = items[0].item_id
    assert input_digest(items, [model], {item: {("CATEGORY", "h1"): FIT}}) != base
    assert input_digest(items, [uuid4()], {}) != base
    assert input_digest(items[1:], [model], {}) != base
    assert input_digest(list(reversed(items)), [model], {}) == base


def test_crosswalk_is_one_to_many_and_allows_gaps(tmp_path):
    path = tmp_path / "cw.json"
    path.write_text('{"taxonomy_version": "1.1-draft", "output01_to_app": {'
                    f'"{FIT}": ["health", "fitness"], "music_and_dance": [], "{FOOD}": "food"'
                    '}}')
    cw = load_crosswalk(path)
    assert cw.app_categories(FIT) == ("fitness", "health")
    assert cw.app_categories("music_and_dance") == () and cw.app_categories(None) == ()
    assert cw.output01_categories(["Fitness"]) == [FIT]
    assert load_crosswalk().output01_to_app == {} or load_crosswalk().taxonomy_version


def test_secondary_cluster_can_carry_the_semantic_fit():
    hits = [ClusterHit(FIT, 0.70, 0.74), ClusterHit(FOOD, 0.22, 0.90, ["p1"])]
    fit = semantic_fit(hits, overall_similarity=0.78, campaign_categories=[FOOD],
                       category_shares={FIT: 0.7, FOOD: 0.22})
    assert fit.best_cluster == FOOD and fit.evidence_item_ids == ("p1",)
    assert fit.score > semantic_fit([], overall_similarity=0.78).score


def test_scores_and_reciprocal():
    sb = brand_side(BrandSideInputs(semantic=0.8, reach=0.4, engagement=0.6, budget=1.0))
    assert "ml" not in sb.weights and abs(sum(sb.weights.values()) - 1) < 1e-3
    underpaid = creator_side(CreatorSideInputs(True, 0.4, 8000, 12000, True))
    assert underpaid.score <= 0.2 and not passes_creator_gate(underpaid.score)
    assert round(reciprocal(0.95, 0.20), 2) == 0.33 and round(reciprocal(0.76, 0.74), 2) == 0.75
    with pytest.raises(ValueError):
        reciprocal(0.5, 0.5, "geometric")


def test_summary_intent_shares_leave_unclear_out_and_renormalise():
    from dataclasses import replace

    items = corpus(food=7, fit=3, gated=2)  # 10 completed, 2 gated
    intents = ["teach"] * 4 + ["inform"] * 2 + ["unclear"] * 3 + [None]
    done = [i for i in items if i.status == "COMPLETED"]
    tagged = [replace(i, intent=v) for i, v in zip(done, intents, strict=True)]
    gated = [replace(i, intent="entertain") for i in items if i.status != "COMPLETED"]
    summary = summarise_creator(tagged + gated, computed_at=NOW,
                                model_versions={"OUTPUT01": None}, digest="d")
    # 6 posts with a usable intent: unclear, missing and gated posts are left out
    assert summary["intent_posts"] == 6
    assert summary["intent_shares"] == {"teach": 0.6667, "inform": 0.3333}
    none = summarise_creator([replace(i, intent=None) for i in done], computed_at=NOW,
                             model_versions={"OUTPUT01": None}, digest="d")
    assert (none["intent_shares"], none["intent_posts"]) == ({}, 0)


def test_summary_format_shares_count_the_posts_that_carry_each_format():
    from dataclasses import replace

    items = [i for i in corpus(food=7, fit=3, gated=2) if i.status == "COMPLETED"]  # 10 posts
    formats = [("review",)] * 4 + [("review", "unboxing_and_setup")] * 2 + [("skit",)] * 3 + [()]
    tagged = [replace(i, editorial_formats=f) for i, f in zip(items, formats, strict=True)]
    summary = summarise_creator(tagged, computed_at=NOW, model_versions={"OUTPUT01": None}, digest="d")
    # a post can carry several formats: the shares are per post and need not add up to 1
    assert summary["format_shares"] == {"review": 0.6, "skit": 0.3, "unboxing_and_setup": 0.2}
    none = summarise_creator([replace(i, editorial_formats=()) for i in items], computed_at=NOW,
                             model_versions={"OUTPUT01": None}, digest="d")
    assert none["format_shares"] == {}
