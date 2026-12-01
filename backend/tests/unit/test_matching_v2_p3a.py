"""Matching v2 P3-A: content-aware cards (circularity guard), judge pair sets, side-by-side sheet layout."""

from datetime import UTC, datetime

import pytest

from app.ml.training.human_sheets import page as pg
from app.ml.training.human_sheets import sheet as sh
from app.ml.training.matching_v2 import cards as cd
from app.ml.training.matching_v2 import judge_sets as js

MODEL_FIELDS = {
    # A+C1 / Output01-03 outputs, derived fields, signals, scores and arms: none may reach a card.
    "content_analysis": "LEAK", "content_areas": "LEAK", "category": "LEAK", "subcategory": "LEAK",
    "subcategory_score": "LEAK", "subject_tags": "LEAK", "editorial_formats": "LEAK", "intent": "LEAK",
    "commercial_intent": "LEAK", "language_group": "LEAK", "label": "LEAK", "label_score": "LEAK",
    "result_json": "LEAK", "field_sources": "LEAK", "subcategories": "LEAK", "language_groups": "LEAK",
    "derived_fields": "LEAK", "signals": "LEAK", "score": "LEAK", "content_fit": "LEAK", "arm": "LEAK",
    "S1": "LEAK", "cluster_engagement": "LEAK", "eligibility_hint": "LEAK", "failing_rules": "LEAK",
    "name": "LEAK", "handle": "LEAK", "campaign_id": "LEAK", "creator_id": "LEAK", "v1_brand": "LEAK",
}


def _campaign():
    return {"title": "Summer drop", "brand": "Acme", "vertical": "fashion", "objective": "AWARENESS",
            "compensation": "PAID", "tier": "micro", "platforms": ["INSTAGRAM"], "content_types": ["REEL"],
            "creator_categories": ["fashion"], "languages": ["en"], "geographies": ["IN"], "min_followers": 1000,
            "max_rate_inr": 5000.0, "budget": 20000.0, "age": [18, 30], "gender": "any", "product": "Tee",
            "constraints": [], "raw_brief": "RAW brief text", "brief": "stored brief"}


def _creator():
    return {"headline": "Style notes", "categories": ["fashion"], "languages": ["en"], "topics": ["outfits"],
            "country": "IN", "city": None, "reach_band": "micro",
            "instagram": {"followers": 12000, "engagement_rate": 0.031, "avg_likes": 300.0, "posts_30d": 12,
                          "handle": "LEAK", "real": True},
            "youtube": None, "rates": {"INSTAGRAM_REEL": 4000.0}, "accepted_categories": [],
            "excluded_categories": [], "min_rate_inr": 3000.0, "preferred_models": ["PAID"],
            "max_campaigns_month": 4, "bio": "Hi", "values_statement": None}


def _posts(n=8):
    return [{"post_id": f"p{i}", "caption": f"caption {i}", "platform": "INSTAGRAM", "format": "REEL",
             "published_at": datetime(2026, 1, 1 + i, tzinfo=UTC), "category": "LEAK", "label_score": "LEAK",
             "subcategory": "LEAK"} for i in range(n)]


def test_no_model_output_field_can_reach_a_card():
    campaign = {**_campaign(), **MODEL_FIELDS}
    creator = {**_creator(), **MODEL_FIELDS}
    creator["youtube"] = {"subscribers": 10, **MODEL_FIELDS}
    card = cd.card(campaign, creator, _posts())
    text = card["campaign"] + card["creator"]
    assert "LEAK" not in text
    assert card == cd.card(_campaign(), {**_creator(), "youtube": {"subscribers": 10}}, _posts())


def test_card_uses_raw_brief_and_six_most_recent_posts_by_date():
    card = cd.card(_campaign(), _creator(), _posts(8))
    assert "RAW brief text" in card["campaign"] and "stored brief" not in card["campaign"]
    shown = [line for line in card["creator"].splitlines() if line.startswith("- [")]
    assert len(shown) == 6
    assert shown[0] == "- [instagram reel] caption 7" and shown[-1] == "- [instagram reel] caption 2"
    no_raw = {**_campaign(), "raw_brief": ""}
    assert "stored brief" in cd.card(no_raw, _creator(), [])["campaign"]


def test_recent_posts_skip_empty_captions_and_cut_long_ones():
    posts = [{"post_id": "a", "caption": " ", "published_at": datetime(2026, 5, 1, tzinfo=UTC)},
             {"post_id": "b", "caption": "x" * 500, "published_at": datetime(2026, 4, 1, tzinfo=UTC)}]
    assert [p["post_id"] for p in cd.recent_posts(posts)] == ["b"]
    line = cd.creator_card(_creator(), posts).splitlines()[-1]
    assert len(line) < cd.CAPTION_MAX + 30 and line.endswith("…")


def _rows():
    rows, i = [], 0
    for src in js.SOURCES:
        for lv in range(4):
            for _ in range(50):
                rows.append({"label_source": src, "campaign_id": f"k{i % 150}", "creator_id": f"r{i}",
                             "brand_rating": str(lv), "creator_rating": "3"})
                i += 1
    return rows


def test_quotas_are_even_and_capped():
    q = js.quotas({"a": 1, "b": 50, "c": 50}, 21)
    assert q["a"] == 1 and q["b"] + q["c"] == 20 and abs(q["b"] - q["c"]) <= 1
    with pytest.raises(ValueError):
        js.quotas({"a": 1}, 2)


def test_check_set_is_seeded_stratified_and_capped():
    rows = _rows()
    check = js.check_set(rows, "s", size=40)
    assert len(check) == 40 and check == js.check_set(rows, "s", size=40)
    table = js.strata_table(check)
    assert len(table) == 8 and max(table.values()) - min(table.values()) <= 1
    per_campaign = {}
    for r in check:
        per_campaign[r["campaign_id"]] = per_campaign.get(r["campaign_id"], 0) + 1
    assert max(per_campaign.values()) <= 2


def test_dev_and_examples_stay_outside_the_check_set():
    rows = _rows()
    check = js.check_set(rows, "s", size=20)
    dev, ex = js.dev_and_examples(rows, check, "d", dev_size=10)
    used = {r["campaign_id"] for r in check} | {r["creator_id"] for r in check}
    for r in dev + ex:
        assert r["campaign_id"] not in used and r["creator_id"] not in used
    assert len(ex) == 6 and sorted(js.level(r) for r in ex) == [0, 0, 1, 2, 2, 3]
    assert not ({r["campaign_id"] for r in dev} & {r["campaign_id"] for r in ex})


def test_block_columns_reach_the_sheet_and_page_but_not_older_sheets():
    spec = {"sheet_id": "s", "title": "t", "seed": "x", "items": [{"ref": "a", "blocks": [{"label": "A", "text": "1"}]}],
            "fields": [{"name": "r", "kind": "rating"}]}
    plain, _ = sh.build(spec)
    assert "block_columns" not in plain
    wide, _ = sh.build({**spec, "block_columns": 2})
    assert wide["block_columns"] == 2
    assert pg.PAGE_VERSION == "rule-h-3" and "blockcols" in pg.render(wide, sh.sheet_hash(wide))


def test_without_posts_removes_only_the_posts_section():
    c = cd.card(_campaign(), _creator(), _posts())
    bare = cd.without_posts(c)
    assert bare["campaign"] == c["campaign"]
    assert c["creator"].startswith(bare["creator"]) and "caption" not in bare["creator"]
    assert "most recent posts" not in bare["creator"] and bare["creator"].endswith("values: -")


def test_pool_draw_takes_2_2_1_by_tercile_or_all():
    pool = {"k1": [{"creator_pid": f"c{i}", "b0": i / 10} for i in range(9)],
            "k2": [{"creator_pid": f"d{i}", "b0": 0.5} for i in range(3)]}
    drawn = js.pool_draw(pool, "s")
    k1 = sorted(r["b0"] for r in drawn if r["creator_pid"].startswith("c"))
    assert len(k1) == 5 and sum(b >= 0.6 for b in k1) == 2 and sum(b <= 0.2 for b in k1) == 1
    assert len([r for r in drawn if r["creator_pid"].startswith("d")]) == 3
    assert drawn == js.pool_draw(pool, "s")


def test_label_queue_puts_repeats_in_later_batches():
    ids = [f"L{i:04d}" for i in range(1, 101)]
    batches, repeats = js.label_queue(ids, "s", 0.05, 25)
    assert len(repeats) == 5
    flat = [c for b in batches for c in b]
    assert sorted(c for c in flat if c.startswith("L")) == ids and len(flat) == 105
    where = {c: n for n, b in enumerate(batches) for c in b}
    assert all(where[r] > where[o] for r, o in repeats.items())
    assert (batches, repeats) == js.label_queue(ids, "s", 0.05, 25)


def test_test_draw_gold_plus_vertical_and_ten_pairs():
    labelled = [(f"k{i}", f"r{j}") for i in range(12) for j in range(12 if i % 2 else 8)]
    vertical = {f"k{i}": ("beauty" if i < 6 else "tech") for i in range(12)}
    camps, pairs = js.test_draw(["k0", "k1"], labelled, vertical, "s", extra=4, per_campaign=10)
    assert {"k0", "k1"} <= set(camps) and len(camps) == 6
    rest = [c for c in camps if c not in ("k0", "k1")]
    assert sorted(vertical[c] for c in rest) == ["beauty", "beauty", "tech", "tech"]
    per = {c: sum(p[0] == c for p in pairs) for c in camps}
    assert all(per[c] == (10 if int(c[1:]) % 2 else 8) for c in camps)
    assert (camps, pairs) == js.test_draw(["k0", "k1"], labelled, vertical, "s", extra=4, per_campaign=10)
    with pytest.raises(ValueError):
        js.test_draw(["kz"], labelled, vertical, "s")
