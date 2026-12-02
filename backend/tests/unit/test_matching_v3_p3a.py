"""Matching v3 P3-A: card guard, candidate pools, judge sets and answer validation on synthetic fixtures."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.ml.training.matching_v3 import cards as cd
from app.ml.training.matching_v3 import labels as lb

CAMPAIGN = {"title": "Glow launch", "brand": "Acme", "vertical": "beauty", "objective": "AWARENESS",
            "compensation": "PAID", "tier": "MICRO", "platforms": ["INSTAGRAM"], "content_types": ["INSTAGRAM_REEL"],
            "creator_categories": ["beauty"], "languages": ["en"], "geographies": ["IN-MH"], "min_followers": 12345,
            "max_rate_inr": 77777, "budget": 999999, "age": [18, 30], "gender": "ALL", "product": "serum",
            "constraints": ["no competitor brands"], "raw_brief": "We want honest skincare reels."}
CREATOR = {"headline": "Skincare explainer", "categories": ["beauty"], "languages": ["en"], "topics": ["skincare"],
           "country": "Atlantis", "city": "Gotham", "reach_band": "MID_TIER",
           "instagram": {"followers": 54321, "engagement_rate": 0.031, "avg_likes": 4242, "posts_30d": 9},
           "rates": {"INSTAGRAM_REEL": 31337}, "accepted_categories": ["Beauty"], "excluded_categories": ["Alcohol"],
           "min_rate_inr": 26262, "preferred_models": ["PAID"], "max_campaigns_month": 4,
           "bio": "I explain skincare.", "values_statement": "Honest reviews."}
POSTS = [{"caption": f"post {i} about serums", "platform": "INSTAGRAM", "format": "REEL",
          "published_at": datetime(2026, 1, i + 1), "post_id": f"p{i}"} for i in range(8)]
REQ = {"categories": ["beauty_and_personal_care"], "subcategories": ["beauty_and_personal_care__skincare"],
       "subject_tags": [], "formats_wanted": ["tutorial_and_how_to"], "formats_not_wanted": [], "intents": ["teach"],
       "commercial_intents": ["brand_sponsored"], "language_groups": ["english"]}
NAMES = {"beauty_and_personal_care": "Beauty & personal care", "beauty_and_personal_care__skincare": "Skincare",
         "tutorial_and_how_to": "Tutorial & how-to", "teach": "Teach", "english": "English"}

POISON = {
    # A+C1 outputs and content summaries
    "content_summary": "POISON_SUMMARY", "content_analysis": "POISON_ANALYSIS", "category_shares": "POISON_SHARES",
    "predicted_category": "POISON_PRED", "subcategory_profile": "POISON_SUBPROF", "label": "POISON_LABEL",
    "sublabel": "POISON_SUBLABEL", "intent": "POISON_INTENT", "commercial_intent": "POISON_COMMERCIAL",
    "clusters": "POISON_CLUSTERS",
    # CA, scores, ranks, arms
    "ca": "POISON_CA", "c_sub": "POISON_CSUB", "best_post": "POISON_BEST", "sb": "POISON_SB", "sc": "POISON_SC",
    "sr": "POISON_SR", "rank": "POISON_RANK", "arm": "CF1", "arm_name": "POISON_ARM", "gate_pass": "POISON_GATE",
    "da": "POISON_DA", "sources": "B0:warm", "b0_rank": "POISON_B0RANK", "category_fit": "POISON_CATFIT",
    # ids and labels
    "creator_pid": "ck_POISONPID", "campaign_id": "POISON_CID", "id": "POISON_ID", "handle": "@poison_handle",
    "brand_rating": "POISON_RATING",
}


def _all(card):
    return "\n".join(v for side in card.values() for v in side.values())


def test_no_model_output_score_rank_arm_or_id_reaches_a_card():
    posts = [{**p, **POISON} for p in POSTS]
    req = {**REQ, **POISON}
    card = cd.cards({**CAMPAIGN, **POISON}, {**CREATOR, **POISON}, posts, req, {**NAMES, **POISON})
    text = _all(card)
    for value in POISON.values():
        assert value not in text, value
    for word in ("POISON", "CF1", "B0", "HY", "CF2"):
        assert word not in text


def test_reduced_card_drops_budget_rates_followers_location():
    card = cd.cards(CAMPAIGN, CREATOR, POSTS, REQ, NAMES)
    full, reduced = _all({"f": card["full"]}), _all({"r": card["reduced"]})
    for hidden in ("77,777", "999,999", "12,345", "IN-MH", "54,321", "31,337", "26,262", "Atlantis", "Gotham",
                   "MID_TIER", "MICRO"):
        assert hidden in full, hidden
        assert hidden not in reduced, hidden
    for shown in ("We want honest skincare reels.", "Brand's requirements", "Skincare", "post 7 about serums"):
        assert shown in reduced and shown in full


def test_requirements_box_in_words():
    box = cd.requirements_box(REQ, NAMES)
    assert "- Subcategories: Skincare" in box
    assert "- Topics: not stated" in box
    assert "- Kind of promotion: brand-sponsored promotion" in box
    assert "not wanted" not in box  # never derived, so left out when empty
    assert "beauty_and_personal_care__skincare" not in box


def test_six_most_recent_posts_by_date():
    reduced = cd.cards(CAMPAIGN, CREATOR, POSTS, REQ, NAMES)["reduced"]["creator"]
    shown = [line for line in reduced.splitlines() if line.startswith("- [")]
    assert len(shown) == 6 and "post 7" in shown[0] and "post 2" in shown[-1]


# ---- candidate pools -------------------------------------------------------------------------------------------------
def _lists(tops):
    return {(a, c): tops.get((a, c), []) for a in lb.POOL_ARMS for c in lb.CONDITIONS}


def test_pool_union_and_fill_to_20():
    tops = {("B0", "warm"): [f"a{i}" for i in range(10)], ("CF1", "warm"): [f"a{i}" for i in range(5, 15)]}
    eligible = [f"a{i}" for i in range(15)] + [f"z{i}" for i in range(30)]
    pool = lb.candidate_pool(_lists(tops), eligible, "s", "c1")
    pids = [p["creator_pid"] for p in pool]
    assert len(pids) == 20 and len(set(pids)) == 20
    assert set(pids[:15]) == {f"a{i}" for i in range(15)}
    assert sum(p["sources"] == ["fill"] for p in pool) == 5
    assert pool == lb.candidate_pool(_lists(tops), eligible, "s", "c1")  # seeded


def test_pool_cap_keeps_b0_and_cf1_warm_first():
    tops = {(a, c): [f"{a}{c}{i}" for i in range(10)] for a in lb.POOL_ARMS for c in lb.CONDITIONS}
    pool = [p["creator_pid"] for p in lb.candidate_pool(tops, [], "s", "c1")]
    assert len(pool) == lb.CAP
    assert pool[:20] == [f"B0warm{i}" for i in range(10)] + [f"CF1warm{i}" for i in range(10)]
    assert {p[:-1] for p in pool[20:]} <= {f"{a}{c}" for a in lb.POOL_ARMS for c in lb.CONDITIONS}
    assert all(p.endswith("0") for p in pool[20:])  # round-robin: rank 1 of the other lists first


# ---- judge sets ------------------------------------------------------------------------------------------------------
def test_check_set_bands_and_caps():
    pairs = [{"campaign_id": f"c{c}", "creator_pid": f"k{c}_{r}", "b0_rank": r} for c in range(40)
             for r in (1, 2, 3, 15, 20, 60, 90, 250)]
    chosen = lb.check_set(pairs, "seed", size=100)
    assert len(chosen) == 100
    bands = {p["band"] for p in chosen}
    assert bands == {"1-10", "11-50", "51-200", "201+"}
    per = {}
    for p in chosen:
        per[p["campaign_id"]] = per.get(p["campaign_id"], 0) + 1
    assert max(per.values()) <= lb.MAX_PER_CAMPAIGN
    assert chosen == lb.check_set(pairs, "seed", size=100)


def test_band():
    assert lb.band(1) == "1-10" and lb.band(11) == "11-50" and lb.band(200) == "51-200" and lb.band(999) == "201+"


# ---- answers ---------------------------------------------------------------------------------------------------------
def test_answer_validation_and_merge():
    keys = {"k001", "k002"}
    content = [{"pair_key": "k001", "content_fit": 4, "reason": "posts match"},
               {"pair_key": "k002", "content_fit": 1, "reason": "off topic"}]
    full = [{"pair_key": "k002", "brand_overall": 2, "creator_accept": 3, "reason": "pay ok"},
            {"pair_key": "k001", "brand_overall": 5, "creator_accept": 4, "reason": "strong"}]
    assert lb.answer_problems(content, "content", keys) == []
    assert lb.answer_problems(full, "full", keys) == []
    merged = lb.merge(content, full)
    assert merged[0] == {"pair_key": "k001", "content_fit": 4, "brand_overall": 5, "creator_accept": 4,
                         "reason": "Content: posts match | Overall: strong"}
    assert [list(m) for m in merged] == [list(lb.MERGED_KEYS)] * 2


@pytest.mark.parametrize(("items", "needle"), [
    ([{"pair_key": "k001", "content_fit": 6, "reason": "x"}], "integer 1-5"),
    ([{"pair_key": "k001", "content_fit": True, "reason": "x"}], "integer 1-5"),
    ([{"pair_key": "k001", "content_fit": 3, "reason": ""}], "reason missing"),
    ([{"pair_key": "k001", "content_fit": 3, "reason": "see @someone"}], "handle"),
    ([{"pair_key": "k001", "content_fit": 3, "reason": "x", "extra": 1}], "keys must be"),
    ([{"pair_key": "k009", "content_fit": 3, "reason": "x"}], "not a key"),
    ([{"pair_key": "k001", "content_fit": 3, "reason": "x"}] * 2, "appears 2 times"),
    ([{"pair_key": "k001", "content_fit": 3, "reason": "x"}], "keys missing"),
])
def test_answer_problems(items, needle):
    keys = {"k001"} if needle != "keys missing" else {"k001", "k002"}
    assert any(needle in e for e in lb.answer_problems(items, "content", keys))


def test_wrong_pass_shape_refused():
    keys = {"k001"}
    assert lb.answer_problems([{"pair_key": "k001", "content_fit": 3, "reason": "x"}], "full", keys)
    assert lb.answer_problems([], "content", keys)


# ---- rule-h-4 page: blocks revealed after a field ----------------------------------------------------------------------
def _spec(blocks):
    return {"sheet_id": "t", "title": "t", "seed": "s", "fields": [{"name": "content_fit", "kind": "rating",
                                                                    "options": [1, 2, 3, 4, 5]}],
            "items": [{"ref": "r1", "blocks": blocks}]}


def test_after_block_kept_and_checked():
    from app.ml.training.human_sheets import page as pg
    from app.ml.training.human_sheets import sheet as sh

    sheet, _ = sh.build(_spec([{"label": "a", "text": "x"}, {"label": "b", "text": "y", "after": "content_fit"}]))
    assert "after" not in sheet["items"][0]["blocks"][0]  # absent unless asked: older sheet hashes unchanged
    assert sheet["items"][0]["blocks"][1]["after"] == "content_fit"
    assert pg.PAGE_VERSION == "rule-h-4" and "b.after" in pg.render(sheet, sh.sheet_hash(sheet))
    with pytest.raises(sh.SheetError):
        sh.build(_spec([{"label": "b", "text": "y", "after": "nope"}]))


def test_scale_1_to_5_marks_validated():
    from app.ml.training.human_sheets import sheet as sh

    sheet, _ = sh.build(_spec([{"label": "a", "text": "x"}]))
    field = sheet["fields"][0]
    assert sh.mark_problem(field, 5) is None and sh.mark_problem(field, 0) and sh.mark_problem(field, 6)


def test_page_export_import_roundtrip(tmp_path):
    import json as _json

    from app.ml.training.human_sheets import sheet as sh
    from app.ml.training.human_sheets.files import build_folder, import_export, load_sheet

    spec = _spec([{"label": "a", "text": "x"}, {"label": "b", "text": "y", "after": "content_fit"}])
    folder = build_folder(tmp_path, spec)
    sheet, digest = load_sheet(folder)
    key = sheet["items"][0]["key"]
    export = {"sheet_id": "t", "sheet_hash": digest, "rater": "r", "items": {key: {"marks": {"content_fit": 4}}}}
    path = tmp_path / "t_20261202-1200.json"
    path.write_text(_json.dumps(export))
    report = import_export(folder, path)
    assert report["done"] == 1 and report["export_sha256"]
    bad = tmp_path / "bad.json"
    bad.write_text(_json.dumps({**export, "sheet_hash": "0" * 64}))
    with pytest.raises(sh.SheetError):
        import_export(folder, bad)
