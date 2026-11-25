"""One taxonomy for creators, campaigns and brands: the legacy crosswalk, normalise-on-read,
``related``, the ids new writes store, brief words -> ids, GET /taxonomy and the backfill plan."""

import hashlib
import json

import pytest

from app.core import taxonomy
from app.core.matching.config import load_matching_config
from app.core.taxonomy import brief_words, resolve
from app.core.taxonomy import normalise as n
from app.models.brand_profile import ALLOWED_VERTICALS, BRAND_VERTICALS
from app.services.taxonomy import TaxonomyService
from scripts import backfill_taxonomy_ids as backfill

TAXONOMY_SHA256 = "60797139aba259658109bdf896954a000a083712175edabc13b233c3a587b0a8"
# Every category word stored on Supabase on 2026-11-25 (creator categories, campaign category,
# preferred / creator categories, brand vertical).
LEGACY_IN_THE_DATA = (
    "lifestyle", "food", "beauty", "music", "fitness", "tech", "fashion", "travel", "comedy",
    "kids", "yoga", "education", "film", "dance", "nutrition", "parenting", "auto", "art",
    "gaming", "finance", "health", "entertainment",
)


def test_the_shared_taxonomy_file_is_unchanged():
    assert hashlib.sha256(taxonomy.PATH.read_bytes()).hexdigest() == TAXONOMY_SHA256
    assert taxonomy.version() == n.crosswalk()["taxonomy_version"] == "1.1-draft"


def test_every_crosswalk_key_maps_to_a_selectable_id():
    selectable = set(n.category_ids())
    assert "unclear" not in selectable and len(selectable) == 14
    assert list(n.crosswalk()["selectable_category_ids"]) == list(n.category_ids())
    for word, entry in n.crosswalk()["legacy_to_taxonomy"].items():
        assert entry["category_id"] in selectable, word
        if entry.get("subcategory_id"):
            assert entry["subcategory_id"] in n.subcategory_ids(entry["category_id"]), word
        for option in entry.get("options", []):
            assert option in selectable, word
        ref = n.normalise_category(word)
        # a word that is also a category id (comedy, fashion, travel) is read as that id
        assert ref is not None and ref.legacy_value == (None if word in selectable else word)


def test_every_legacy_value_in_the_data_is_covered():
    for word in (*LEGACY_IN_THE_DATA, *BRAND_VERTICALS):
        assert n.normalise_category(word) is not None, word
    ambiguous = [w for w in LEGACY_IN_THE_DATA if n.normalise_category(w).needs_confirmation]
    assert ambiguous == ["entertainment"]


@pytest.mark.parametrize(("value", "category", "subcategory", "legacy"), [
    ("food_and_cooking", "food_and_cooking", None, None),
    ("food_and_cooking__recipes", "food_and_cooking", "food_and_cooking__recipes", None),
    ("food", "food_and_cooking", None, "food"),
    ("  FITNESS ", "health_and_wellness", None, "fitness"),
    ("Life Style", "lifestyle_and_daily_life", None, "lifestyle"),
    ("gaming", "other", "other__gaming", "gaming"),
    ("technology", "tech_and_gadgets", None, "technology"),
])
def test_ids_are_kept_and_legacy_words_go_through_the_crosswalk(value, category, subcategory,
                                                                legacy):
    ref = n.normalise_category(value)
    assert (ref.category_id, ref.subcategory_id, ref.legacy_value) == (category, subcategory, legacy)
    assert ref.needs_confirmation is False and ref.was_legacy is (legacy is not None)


@pytest.mark.parametrize("value", ["unclear", "Unclear", "knitting", "", "   ", None, 7, "Alcohol",
                                   "Consumer Electronics", "food_and_cooking__nope"])
def test_unclear_unknown_and_empty_values_have_no_reading(value):
    assert n.normalise_category(value) is None
    assert n.related(value, "food") == 0.0


def test_entertainment_is_ambiguous_until_the_campaign_resolves_it():
    ref = n.normalise_category("entertainment")
    assert ref.needs_confirmation and ref.options == ("music_and_dance", "comedy", "film_and_tv")
    assert n.related(ref, "comedy") == 0.0  # unresolved: matches nothing
    assert n.normalise_category("entertainment", ["comedy"]).category_id == "comedy"
    assert n.normalise_category("entertainment", ["film", "lifestyle"]).category_id == "film_and_tv"
    # most hits wins; a tie goes music_and_dance > comedy > film_and_tv
    assert n.normalise_category("entertainment", ["comedy", "music", "dance"]).category_id == (
        "music_and_dance")
    assert n.normalise_category("entertainment", ["film", "comedy"]).category_id == "comedy"
    assert n.normalise_category("entertainment", ["travel", "food"]).needs_confirmation
    resolved = n.normalise_category("entertainment", ["comedy"])
    assert resolved.legacy_value == "entertainment" and n.related(resolved, "comedy") == 1.0


def test_a_brand_vertical_follows_the_majority_of_its_campaigns():
    campaigns = [n.normalise_category("entertainment", h) for h in (["comedy"], ["comedy"], ["music"])]
    majority = n.resolve_vertical("entertainment", campaigns)
    assert (majority.category_id, majority.source) == ("comedy", "majority")
    fallback = n.resolve_vertical("entertainment", [])
    assert (fallback.category_id, fallback.source) == ("film_and_tv", "default")
    assert fallback.needs_confirmation is False and fallback.legacy_value == "entertainment"
    assert resolve.brand_vertical("entertainment", campaigns) == majority
    assert n.resolve_vertical("beauty", campaigns).category_id == "beauty_and_personal_care"
    assert n.resolve_vertical(None, campaigns) is None


def test_related():
    assert n.related("food", "food_and_cooking") == 1.0
    assert n.related("fitness", "yoga") == 1.0  # both are Health & wellness
    assert n.related("food_and_cooking__recipes", "food_and_cooking__recipes") == 1.0
    assert n.related("food_and_cooking__recipes", "food") == 1.0
    assert n.related("food_and_cooking__recipes", "food_and_cooking__restaurants_and_eating_out") == 0.7
    assert n.related("food", "travel") == 0.0
    # the values are the category_relatedness block of scoring-v1.yaml, not constants here
    values = load_matching_config().scoring.category_relatedness
    assert n._relatedness() == values and not hasattr(n, "SIBLING")
    assert n.related("food_and_cooking__recipes", "food_and_cooking__restaurants_and_eating_out") == (
        values.sibling_subcategories)
    assert n.related("food", "food") == values.same_category
    assert n.related("food", "travel") == values.otherwise
    # "Other" is a catch-all: only the same named subcategory counts.
    assert n.related("gaming", "other__gaming") == 1.0
    assert n.related("gaming", "auto") == 0.0 and n.related("other", "gaming") == 0.0
    assert n.related("pets", "sports") == 0.0 and n.related("pets", "pets") == 1.0
    wanted = n.normalise_categories(["food", "kids"])
    assert n.best_related(wanted, n.normalise_categories(["parenting", "tech"])) == 1.0
    assert n.best_related(wanted, []) == 0.0


def test_normalise_categories_keeps_order_and_drops_repeats():
    refs = n.normalise_categories(["fitness", "yoga", "junk", "food", "food_and_cooking", None])
    assert [r.id for r in refs] == ["health_and_wellness", "food_and_cooking"]


def test_new_writes_store_ids():
    assert n.to_stored_id("food") == "food_and_cooking"
    assert n.to_stored_id("food_and_cooking__recipes") == "food_and_cooking__recipes"
    assert n.to_stored_id("gaming") == "other__gaming"
    assert n.to_stored_id("food_and_cooking__recipes", level="category") == "food_and_cooking"
    assert n.to_stored_ids(["food", "Food ", "fitness", "health", " "]) == [
        "food_and_cooking", "health_and_wellness"]
    with pytest.raises(n.TaxonomyInputError, match="pick one of Music & dance, Comedy, Film & TV"):
        n.to_stored_id("entertainment")
    for unknown in ("knitting", "unclear", "Alcohol"):
        with pytest.raises(n.TaxonomyInputError, match="is not a category we know"):
            n.to_stored_id(unknown)
    # every id a vertical write can produce is allowed by ck_brand_vertical
    assert set(n.category_ids()) <= set(ALLOWED_VERTICALS)


@pytest.mark.parametrize(("word", "suggested"), [
    ("sports", "Health & wellness / Fitness & workouts"),
    ("pets", "Lifestyle & daily life, Other"),
    ("Sustainability", "Lifestyle & daily life / Home & interiors, Other"),
])
def test_words_without_a_term_are_read_as_other_but_refused_on_write(word, suggested):
    ref = n.normalise_category(word)  # old rows keep reading as Other / Other
    assert (ref.category_id, ref.subcategory_id) == ("other", "other__other_other")
    assert n.write_options(word) and all(n.normalise_category(i) for i in n.write_options(word))
    with pytest.raises(n.TaxonomyInputError, match=f"pick one of {suggested}"):
        n.to_stored_id(word)
    with pytest.raises(n.TaxonomyInputError, match="pick one of"):
        n.to_stored_ids(["food", word])
    # the id itself, and ordinary words, are still writable
    assert n.to_stored_id("other__other_other") == "other__other_other"
    assert n.write_options("food") == () == n.write_options("other__other_other")


def test_a_campaign_category_is_resolved_at_read_time_in_three_steps():
    # a) the campaign's preferred categories
    a = resolve.campaign_category("entertainment", ["comedy", "music"], ["a film night"])
    assert (a.category_id, a.source) == ("music_and_dance", "preferred")
    # b) else the words of its brief, title and product (only the options count)
    b = resolve.campaign_category(
        "entertainment", ["travel", "food"],
        ["Screening Night – Delhi", "Snacks and a new comedy special, plus one more comedy set"])
    assert (b.category_id, b.source) == ("comedy", "brief")
    tie = resolve.campaign_category("entertainment", [], ["a movie with a great song"])
    assert (tie.category_id, tie.source) == ("music_and_dance", "brief")
    # c) else the default, marked as such
    c = resolve.campaign_category("entertainment", ["travel"], ["Wedding season sale", None])
    assert (c.category_id, c.source, c.needs_confirmation) == ("film_and_tv", "default", False)
    assert c.legacy_value == "entertainment" and n.related(c, "film") == 1.0
    # everything else is already one reading
    plain = resolve.campaign_category("fitness", ["food"], ["a comedy show"])
    assert (plain.category_id, plain.source) == ("health_and_wellness", "stored")
    assert resolve.campaign_category(None, ["food"]) is None
    assert resolve.campaign_category("knitting", [], ["comedy"]) is None


def test_display_names():
    assert n.display_name("food_and_cooking") == "Food & cooking"
    assert n.display_name("beauty_and_personal_care__skincare") == "Beauty & personal care / Skincare"
    assert n.display_name("food") == "food"


@pytest.mark.parametrize(("brief", "term_id", "words", "tags"), [
    ("Launching our millet snacks this Diwali", "food_and_cooking", ["millet", "snacks"], ["snacks"]),
    ("A skincare serum for acne-prone skin", "beauty_and_personal_care__skincare", ["skincare"],
     ["acne", "serums_and_creams"]),
    ("A kids learning app for ages 3 to 6", "kids_and_parenting__kids_learning",
     ["kids", "kids learning"], []),
    ("Promote our new credit card with cashback", "education_and_finance__personal_finance_and_investing",
     ["credit card"], []),
])
def test_brief_words_become_ids_with_the_words_they_came_from(brief, term_id, words, tags):
    first = brief_words.read_categories(brief)[0]
    assert first.id == term_id
    assert [w.lower() for w in first.words] == words and first.subject_tag_ids == tags
    assert all(w.lower() in brief.lower() for w in first.words)
    assert n.normalise_category(first.id) is not None


def test_brief_reading_is_ordered_capped_and_ignores_everyday_words():
    both = brief_words.read_categories("A kids learning app for ages 3 to 6")
    assert [m.id for m in both] == ["kids_and_parenting__kids_learning", "tech_and_gadgets"]
    assert both[0].label == "Kids & parenting / Kids learning"
    # subject-tag patterns ("budget", "English", "market") never open a category on their own
    assert brief_words.read_categories(
        "We want reels in English, budget 50k, market leaders, top creators only") == []
    many = brief_words.read_categories(
        "food, travel, fashion, beauty, fitness and tech creators for our festive sale")
    assert len(many) == brief_words.MAX_CATEGORIES and many[0].id == "food_and_cooking"
    assert brief_words.read_categories("Makeup tutorials")[0].id == "beauty_and_personal_care__makeup"


def test_synonyms_and_product_categories_point_at_selectable_ids():
    data = brief_words.synonyms()
    for entry in data["synonyms"]:
        assert entry["category_id"] in n.category_ids(), entry
        if entry["subcategory_id"]:
            assert entry["subcategory_id"] in n.subcategory_ids(entry["category_id"]), entry
    for product, ids in data["product_category_to_category"].items():
        assert ids and all(n.normalise_category(i) is not None for i in ids), product
    assert brief_words.product_categories("snacks") == ["food_and_cooking"]
    assert brief_words.product_categories("unknown") == [] == brief_words.product_categories(None)


def test_the_preference_crosswalk_is_used_at_read_time_and_points_at_real_ids():
    data = json.loads(n.PREFERENCE_CROSSWALK_PATH.read_text())
    assert data["status"].startswith("USED at read time")
    assert not n.PREFERENCE_CROSSWALK_PATH.with_name("preference_crosswalk_draft.json").exists()
    for word, entry in data["accepted_to_taxonomy"].items():
        assert all(n.normalise_category(i) is not None for i in entry["taxonomy_ids"]), word
    # these product words are not category words: they have no direct reading
    assert n.normalise_category("Consumer Electronics") is None
    refs, unmapped = n.preference_refs(["Consumer Electronics", "food", "Pet Care", "Space", " "])
    assert [r.subcategory_id or r.category_id for r in refs] == [
        "tech_and_gadgets__smartphones_and_gadgets", "food_and_cooking"]
    assert unmapped == ["Pet Care", "Space"]
    assert n.preference_refs(["entertainment"]) == ([], ["entertainment"])  # ambiguous word


def test_get_taxonomy_serves_pickers_and_the_legacy_list():
    out = TaxonomyService().current()
    categories = [t for t in out.terms if t.kind == "category" and t.selectable]
    assert [t.term_id for t in categories] == list(n.category_ids())
    assert any(t.kind == "subcategory" and t.parent_id == "food_and_cooking" for t in out.terms)
    legacy = {row.legacy_value: row for row in out.legacy_categories}
    assert set(LEGACY_IN_THE_DATA) <= set(legacy)
    assert legacy["fitness"].category_id == "health_and_wellness"
    assert legacy["gaming"].subcategory_id == "other__gaming"
    ent = legacy["entertainment"]
    assert ent.needs_confirmation and ent.category_id is None
    assert ent.options == ["music_and_dance", "comedy", "film_and_tv"]
    assert legacy["sports"].write_options == ["health_and_wellness__fitness_and_workouts"]
    assert legacy["sports"].subcategory_id == "other__other_other" and not legacy["food"].write_options


def test_backfill_plans_values_and_only_applies_on_a_local_database(tmp_path):
    assert backfill._one("food", []) == ("food_and_cooking", False)
    assert backfill._one("food_and_cooking", []) == ("food_and_cooking", False)
    assert backfill._one("knitting", []) == ("knitting", False)  # unknown words are kept
    assert backfill._one("entertainment", []) == ("entertainment", True)
    assert backfill._one("entertainment", ["comedy"]) == ("comedy", False)
    # a brand whose campaigns say nothing gets a read-time default, which is never written
    assert n.resolve_vertical("entertainment", []).source == "default"
    assert backfill._many(["fitness", "yoga", "food"], []) == (
        ["health_and_wellness", "food_and_cooking"], False)

    rows = [
        {"table": "creator_profiles", "id": "a", "column": "categories", "old": ["food"],
         "new": ["food_and_cooking"], "needs_confirmation": False},
        {"table": "brand_profiles", "id": "b", "column": "vertical", "old": "entertainment",
         "new": "entertainment", "needs_confirmation": True},
    ]
    path = tmp_path / "plan.csv"
    backfill.write_csv(rows, path)
    lines = path.read_text().splitlines()
    assert lines[0] == "table,id,column,old,new,needs_confirmation"
    assert lines[1] == 'creator_profiles,a,categories,"[""food""]","[""food_and_cooking""]",False'
    assert lines[2] == "brand_profiles,b,vertical,entertainment,entertainment,True"
    assert backfill._summary(rows) == {
        "creator_profiles.categories": {"to_change": 1, "needs_confirmation": 0},
        "brand_profiles.vertical": {"to_change": 0, "needs_confirmation": 1},
    }

    class _Session:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def deps(host, typed="no"):
        return backfill.Deps(session=_Session, input=lambda prompt: typed, isatty=lambda: True,
                             out=lambda text: None, database_host=lambda: host)

    original = backfill.plan
    backfill.plan = lambda session: rows
    try:
        args = ["--output", str(tmp_path / "out.csv")]
        dry = backfill.main(args, deps("db.example.supabase.co"))
        assert dry["dry_run"] is True and dry["rows_to_change"] == 1
        assert dry["rows_needing_confirmation"] == 1 and dry["written"] == 0
        remote = backfill.main([*args, "--apply"], deps("db.example.supabase.co"))
        assert "only on the LOCAL COPY" in remote["refused"] and remote["written"] == 0
        wrong = backfill.main([*args, "--apply"], deps("127.0.0.1"))
        assert "confirmation did not match" in wrong["refused"] and wrong["applied"] is False
        both = backfill.main([*args, "--apply", "--dry-run"], deps("127.0.0.1"))
        assert "not both" in both["refused"]
    finally:
        backfill.plan = original
