"""Campaign brief annotation (guide v2) on synthetic briefs: the validator, brief styles, the pilot draw,
batches, the summary and the JSON schema."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.ml.training.campaign_annotation import pilot as pl
from app.ml.training.campaign_annotation import validate as va
from app.ml.training.campaign_annotation.config import AnnotationConfig, PilotConfig

TAXONOMY = {"terms": [
    {"kind": "category", "id": "food_and_cooking", "parent_id": None, "rules": {"selectable": True}},
    {"kind": "category", "id": "health_and_wellness", "parent_id": None, "rules": {"selectable": True}},
    {"kind": "subcategory", "id": "food_and_cooking__recipes", "parent_id": "food_and_cooking", "rules": {"selectable": True}},
    {"kind": "subcategory", "id": "health_and_wellness__fitness_and_workouts", "parent_id": "health_and_wellness",
     "rules": {"selectable": True}},
    {"kind": "subject_tag", "id": "healthy_food", "parent_id": "food_and_cooking", "rules": {"selectable": True}},
    {"kind": "editorial_format", "id": "tutorial_and_how_to", "parent_id": None, "rules": {"selectable": True}},
    {"kind": "intent", "id": "teach", "parent_id": None, "rules": {"selectable": True}},
    {"kind": "intent", "id": "unclear", "parent_id": None, "rules": {"selectable": False}},
    {"kind": "commercial_intent", "id": "brand_sponsored", "parent_id": None, "rules": {"selectable": True}},
    {"kind": "commercial_intent", "id": "affiliate_marketplace", "parent_id": None, "rules": {"selectable": True}},
    {"kind": "language", "id": "english", "parent_id": None, "rules": {"selectable": True}},
    {"kind": "language", "id": "hindi", "parent_id": None, "rules": {"selectable": True}},
    {"kind": "language", "id": "hinglish", "parent_id": None, "rules": {"selectable": True}},
]}
TERMS = va.terms_by_id(TAXONOMY)
CONFIG = AnnotationConfig()
BRIEF = ("Launching our millet cookies. Creators should show an easy recipe in English for health-conscious moms. "
         "Use code MILLET10. Thoda masti bhi chahiye.")
GIVEN = va.Given(BRIEF, ["food"], ["food_and_cooking"], ["english"])


def good() -> dict:
    return {"campaign_id": "c1", "declared_categories": ["food"],
            "subcategories": [{"id": "food_and_cooking__recipes", "confidence": 0.9, "evidence": "show an easy recipe"}],
            "subject_tags": [{"id": "healthy_food", "confidence": 0.8, "evidence": "millet cookies"}],
            "editorial_formats": [{"id": "tutorial_and_how_to", "confidence": 0.7,
                                   "evidence": "inferred: a recipe shows the method"}],
            "intent": [{"id": "teach", "confidence": 0.8, "evidence": "show an easy recipe"}],
            "commercial_intent": [{"id": "affiliate_marketplace", "confidence": 0.85, "evidence": "Use code MILLET10."}],
            "language_groups": [{"id": "english", "confidence": 0.95, "evidence": "in English"}],
            "conflicts": [], "unmapped_terms": [{"term": "Cookies", "dimension": "subject_tags", "mapped_to": None}]}


def problems(record: dict, given: va.Given = GIVEN) -> list[str]:
    return va.record_problems(record, given, TERMS, CONFIG)


def test_a_valid_record_has_no_problems_and_not_stated_is_accepted():
    assert problems(good()) == []
    assert problems(good() | {"subject_tags": "not_stated", "editorial_formats": "not_stated"}) == []


def test_unknown_wrong_kind_and_unselectable_ids_are_refused():
    record = good()
    record["subject_tags"] = [{"id": "food_and_cooking__recipes", "confidence": 0.8, "evidence": "millet cookies"}]
    record["intent"] = [{"id": "unclear", "confidence": 0.5, "evidence": "inferred: thin brief"}]
    out = problems(record)
    assert any("unknown subject_tag id" in p for p in out)
    assert any("not selectable" in p for p in out)


def test_counts_repeats_and_empty_lists_are_refused():
    record = good()
    value = record["commercial_intent"][0]
    record["commercial_intent"] = [value, copy.deepcopy(value), copy.deepcopy(value)]
    record["subcategories"] = []
    out = problems(record)
    assert "commercial_intent: 3 values, allowed 1-2" in out
    assert "commercial_intent: affiliate_marketplace repeated" in out
    assert "subcategories: 0 values, allowed 1-3" in out


@pytest.mark.parametrize(("evidence", "message"), [
    ("Show An Easy Recipe", "quote not found verbatim in the brief"),
    ("x" * 101, "quote longer than the limit"),
    ("inferred: ", "inferred evidence without a reason"),
    ("inferred: " + "y" * 121, "inferred reason too long"),
    ("inferred:no space", "malformed inferred evidence"),
    ("", "evidence missing"),
])
def test_evidence_must_be_a_verbatim_quote_or_an_inference(evidence, message):
    record = good()
    record["intent"][0]["evidence"] = evidence
    assert any(message in p for p in problems(record))


def test_deal_type_evidence_is_for_commercial_intent_only_and_capped_at_half():
    record = good()
    record["commercial_intent"] = [{"id": "brand_sponsored", "confidence": 0.5, "evidence": "inferred_from_deal_type"}]
    assert problems(record) == []
    record["commercial_intent"][0]["confidence"] = 0.6
    assert any("needs confidence <= 0.5" in p for p in problems(record))
    record = good()
    record["intent"][0]["evidence"] = "inferred_from_deal_type"
    assert any("for commercial_intent only" in p for p in problems(record))


def test_two_commercial_intents_are_allowed():
    record = good()
    record["commercial_intent"].append({"id": "brand_sponsored", "confidence": 0.6, "evidence": "inferred: paid post"})
    assert problems(record) == []


def test_required_language_groups_and_hinglish_evidence():
    record = good()
    assert any("required group hindi missing" in p
               for p in problems(record, va.Given(BRIEF, ["food"], ["food_and_cooking"], ["english", "hindi"])))
    record["language_groups"].append({"id": "hinglish", "confidence": 0.6, "evidence": "inferred: brief style"})
    assert any("hinglish needs a quote" in p for p in problems(record))
    record["language_groups"][-1]["evidence"] = "Thoda masti bhi chahiye."
    assert problems(record) == []


def test_required_groups_follow_the_m36_map_without_hinglish():
    groups = va.required_groups(["en", "hi", "ta", "bn", "xx"], CONFIG.language_map)
    assert groups == ["english", "hindi", "other_indian_languages_and_dialects"]


def test_unmapped_terms_and_conflicts_are_checked():
    record = good()
    record["unmapped_terms"] = [{"term": "biscuits", "dimension": "subject_tags", "mapped_to": None},
                                {"term": "cookies", "dimension": "intent", "mapped_to": "teach"},
                                {"term": "cookies", "dimension": "subject_tags", "mapped_to": "teach"},
                                {"term": "cookies", "dimension": "colour", "mapped_to": None},
                                {"term": "cookies"}]
    record["conflicts"] = ["", "x" * 201]
    out = problems(record)
    assert "unmapped_terms: 'biscuits' not found in the brief" in out
    assert "unmapped_terms: 'cookies' mapped to 'teach', which is not in subject_tags" in out
    assert "unmapped_terms: unknown dimension 'colour'" in out
    assert "unmapped_terms: each item needs exactly term, dimension, mapped_to" in out
    assert any(p.startswith("conflicts:") for p in out)
    assert not any("intent" in p and "teach" in p and "not in intent" in p for p in out)


def test_outside_declared_flag_must_match_the_declared_categories():
    record = good()
    outside = {"id": "health_and_wellness__fitness_and_workouts", "confidence": 0.6, "evidence": "health-conscious moms"}
    record["subcategories"].append(outside)
    assert any("outside_declared flag must be set" in p for p in problems(record))
    outside["flags"] = ["outside_declared"]
    assert problems(record) == []
    record["subcategories"][0]["flags"] = ["outside_declared"]
    assert any("flag must be absent" in p for p in problems(record))


def test_no_flag_is_required_when_nothing_is_declared_and_flags_stay_on_subcategories():
    given = va.Given(BRIEF, [], [], ["english"])
    record = good() | {"declared_categories": []}
    assert problems(record, given) == []
    record["intent"][0]["flags"] = ["outside_declared"]
    assert "intent: only subcategories carry flags" in problems(record, given)


def test_fields_and_declared_categories_are_checked():
    record = good() | {"extra": 1}
    del record["conflicts"]
    record["declared_categories"] = ["fashion"]
    out = problems(record)
    assert "missing field conflicts" in out and "unexpected field extra" in out
    assert "declared_categories differ from the stored preferred_categories" in out


def test_file_problems_flag_unknown_and_repeated_campaigns():
    records = [good(), good(), good() | {"campaign_id": "zz"}]
    inputs = {"c1": {"brief": BRIEF, "declared_categories": ["food"], "declared_category_ids": ["food_and_cooking"],
                     "languages": ["en"]}}
    out = va.file_problems(records, inputs, TERMS, CONFIG)
    assert out["c1"] == ["campaign annotated more than once"]
    assert out["zz"] == ["campaign_id not in the exported input"]


@pytest.mark.parametrize(("text", "style"), [
    ("Humein aise creators chahiye jo product ka review karein aur apna experience batao", "hinglish"),
    ("New serum launch. Show your routine.", "minimal"),
    ("Brief for our launch of a new range of shoes for runners across India this winter season\n"
     "- show a run\n- talk about grip\n- tag us\n- use the code\nplus more words to pass the minimal limit here now",
     "bullets"),
    ("We are launching a new range of running shoes in India this winter and want creators who run regularly "
     "to show them on their morning runs, talk about grip and comfort, and share an honest review with their "
     "followers before the festive sale starts next month.", "formal"),
])
def test_brief_style(text, style):
    assert pl.brief_style(text, PilotConfig()) == style


def test_pilot_sample_meets_style_minimums_is_deterministic_and_covers_categories():
    campaigns = [{"campaign_id": f"c{i}", "style": pl.STYLES[i % 4], "category": f"cat{i % 7}",
                  "objective": ("AWARENESS", "SALES")[i % 2]} for i in range(80)]
    config = PilotConfig(size=12, style_minimums=(("hinglish", 2), ("minimal", 2), ("bullets", 2)))
    first = pl.pilot_sample(campaigns, config)
    assert first == pl.pilot_sample(list(reversed(campaigns)), config)
    styles = [c["style"] for c in first]
    assert len(first) == 12 and len({c["campaign_id"] for c in first}) == 12
    assert all(styles.count(s) >= 2 for s in ("hinglish", "minimal", "bullets"))
    assert len({c["category"] for c in first}) == 7


def test_batches_put_the_pilot_first_and_split_the_rest_evenly():
    ids = [f"c{i}" for i in range(529)]
    out = pl.batches(ids, ids[:20], 51, "seed")
    assert out[0] == ids[:20] and len(out) == 11
    assert all(50 <= len(b) <= 51 for b in out[1:])
    assert sorted(c for b in out for c in b) == sorted(ids)
    assert out == pl.batches(list(reversed(ids)), ids[:20], 51, "seed")


def test_summary_counts_fill_rates_conflicts_and_unmapped_terms():
    record = good() | {"conflicts": ["brief says paid, stored deal is BARTER"]}
    other = good() | {"campaign_id": "c2", "subject_tags": "not_stated", "unmapped_terms": [],
                      "commercial_intent": [{"id": "brand_sponsored", "confidence": 0.5,
                                             "evidence": "inferred_from_deal_type"}]}
    out = pl.summary([record, other])
    assert out["subject_tags"]["fill_rate"] == 0.5
    assert out["editorial_formats"]["inferred_share"] == 1.0
    assert out["commercial_from_deal_type_only"] == 1
    assert out["conflicts"] == {"campaigns": 1, "lines": 1}
    assert out["unmapped_terms"]["by_dimension"] == {"subject_tags": {"cookies": {"count": 1, "mapped_to": {"none": 1}}}}
    assert out["outside_declared"] == {"values": 0, "campaigns": 0}


def test_the_json_schema_accepts_a_valid_record_and_rejects_a_bad_count():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((Path(__file__).resolve().parents[3] / AnnotationConfig().schema_file).read_text())
    jsonschema.validate(good(), schema)
    jsonschema.validate(good() | {"intent": "not_stated"}, schema)
    bad = good()
    bad["commercial_intent"] = bad["commercial_intent"] * 3
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)


# ---- Matching v2 gold brief sample ----

def test_gold_style_reads_letters_hinglish_and_minimal_briefs():
    from app.ml.training.campaign_annotation import gold as gd

    config = PilotConfig()
    long = " ".join(["word"] * 45)
    assert gd.gold_style("Subject: Launch – creator brief\n\nDear BrandBridge team,\n" + long, config) == "formal"
    assert gd.gold_style("Hey team! " + long, config) == "bullets_casual"
    assert gd.gold_style("Serum – need 10 creators, IG, Jun.", config) == "minimal"
    assert gd.gold_style("Humein creators chahiye jo review karein aur apna experience batao " + long, config) == "hinglish"


def test_quotas_split_evenly_and_move_a_shortfall_to_the_largest_styles():
    from app.ml.training.campaign_annotation import gold as gd

    styles = ("formal", "bullets_casual", "hinglish", "minimal")
    assert gd.quotas({s: 30 for s in styles}, 20, styles) == {s: 5 for s in styles}
    out = gd.quotas({"formal": 20, "bullets_casual": 27, "hinglish": 16, "minimal": 2}, 15, styles)
    assert out == {"formal": 4, "bullets_casual": 5, "hinglish": 4, "minimal": 2}
    assert sum(gd.quotas({"formal": 3}, 15, styles).values()) == 3


def test_gold_draw_respects_splits_exclusions_and_is_deterministic():
    from app.ml.training.campaign_annotation import gold as gd
    from app.ml.training.campaign_annotation.config import GoldConfig

    styles = ("formal", "bullets_casual", "hinglish", "minimal")
    campaigns = [{"campaign_id": f"{split}{i}", "split": split, "style": styles[i % 4]}
                 for split in ("train", "validation", "test") for i in range(40)]
    config = GoldConfig()
    exclude = {"train0", "train1", "test2"}
    first = gd.draw(campaigns, config, exclude)
    assert first == gd.draw(list(reversed(campaigns)), config, exclude)
    assert [sum(c["split"] == s for c in first) for s in ("train", "validation", "test")] == [20, 15, 15]
    assert not {c["campaign_id"] for c in first} & exclude
    train_styles = [c["style"] for c in first if c["split"] == "train"]
    assert all(train_styles.count(s) == 5 for s in styles)


# ---- Matching v2 gold brief sheet ----

GOLD_TAXONOMY = {"terms": TAXONOMY["terms"] + [
    {"kind": "category", "id": "health_and_wellness_x", "name": "Health", "parent_id": None, "rules": {"selectable": True}},
]}
for _t in GOLD_TAXONOMY["terms"]:
    _t.setdefault("name", _t["id"].replace("_", " ").title())
    _t.setdefault("definition", f"def of {_t['id']}")


def gold_campaign() -> dict:
    return {"campaign_id": "secret-c1", "brief": BRIEF, "declared_categories": ["fitness"],
            "declared_category_ids": ["health_and_wellness"], "languages": ["en", "hi"], "collaboration_model": "PAID"}


def test_gold_sheet_shows_only_what_claude_had_and_groups_declared_first():
    from app.ml.training.campaign_annotation import gold_sheet as gs
    from app.ml.training.human_sheets import sheet as hs

    spec = gs.spec([gold_campaign()], GOLD_TAXONOMY, "gold_test_v1", "seed")
    sheet, key_map = hs.build(spec)
    item = sheet["items"][0]
    assert [b["label"] for b in item["blocks"]] == ["Brief", "Declared categories (as production reads them)",
                                                   "Required languages (ISO codes)", "Stored deal type"]
    assert item["blocks"][1]["text"] == "Health And Wellness" and item["blocks"][2]["text"] == "en, hi"
    assert item["group_first"] == {"subcategories": ["Health And Wellness"]}
    assert key_map == {"i1": "secret-c1"} and "secret" not in hs.canonical(sheet)
    fields = {f["name"]: f for f in sheet["fields"]}
    assert [fields[d]["max"] for d in ("subcategories", "subject_tags", "editorial_formats", "intent",
                                       "commercial_intent", "language_groups")] == [3, 5, 3, 2, 2, 4]
    assert fields["editorial_formats"]["kind"] == "ranked" and all(fields[d]["allow_not_stated"] for d in gs.LABELS)
    assert "unclear" not in [o["value"] for o in fields["intent"]["options"]]
    sub = fields["subcategories"]["options"]
    assert {o["group"] for o in sub} == {"Food And Cooking", "Health And Wellness"} and sub[0]["hint"].startswith("def of")
    assert not {"confidence", "evidence"} & set(hs.canonical(sheet).split('"'))


def test_gold_marks_are_checked_like_the_claude_validator_and_language_rule_warns():
    from app.ml.training.campaign_annotation import gold_sheet as gs

    good = {"subcategories": ["food_and_cooking__recipes"], "subject_tags": "not_stated",
            "editorial_formats": ["tutorial_and_how_to"], "intent": ["teach"], "commercial_intent": ["brand_sponsored"],
            "language_groups": ["english"]}
    assert gs.mark_problems(good, TERMS) == []
    bad = good | {"intent": ["unclear"], "subcategories": ["healthy_food"], "commercial_intent": ["brand_sponsored"] * 3}
    out = gs.mark_problems(bad, TERMS)
    assert "intent: unclear is not selectable" in out
    assert "subcategories: unknown subcategory id 'healthy_food'" in out
    assert "commercial_intent: 3 values, allowed 1-2" in out and "commercial_intent: repeated value" in out
    assert gs.warnings(good, gold_campaign(), CONFIG) == ["language_groups: required group hindi not marked"]
    assert gs.warnings(good | {"language_groups": "not_stated"}, gold_campaign(), CONFIG) == []
