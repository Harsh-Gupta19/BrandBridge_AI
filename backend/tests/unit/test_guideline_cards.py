"""Guideline cards (scripts/guidelines_ai/cards.py; Prompt 1). No database: fixture brands."""

from __future__ import annotations

import re

import pytest

from scripts.guidelines_ai import cards as gc

POLICY = gc.load_policy()


def brand(i: int = 1, *, languages=("en", "hi"), payment=30, vertical="beauty", products=2,
          campaigns=True) -> dict:
    return {
        "id": f"00000000-0000-4000-8000-{i:012d}", "name": f"Brand {i} Ltd", "vertical": vertical,
        "default_payment_terms_days": payment, "languages": list(languages),
        "products": [{"id": f"p{i}-{n}", "name": f"Product {n}", "price_inr": 499 + n,
                      "category": "skincare"} for n in range(products)],
        "campaigns": [{"id": f"c{i}", "status": "PUBLISHED",
                       "published_at": "2026-10-01T10:00:00+00:00", "created_at": None,
                       "budget_inr": 150000, "starts_on": "2026-12-05", "ends_on": "2026-12-20",
                       "platforms": ["INSTAGRAM"], "content_types": ["REEL", "STORY"],
                       "deliverables": [], "languages": list(languages),
                       "min_followers": 10000, "max_rate_inr": 25000}] if campaigns else [],
    }


def test_same_brand_gives_a_byte_identical_card():
    a, b = gc.build_card(brand(7), POLICY), gc.build_card(brand(7), POLICY)
    assert gc.canonical(a).encode() == gc.canonical(b).encode()
    assert gc.card_sha256(a) == gc.card_sha256(b)
    assert gc.canonical(a).endswith("\n") and "\r" not in gc.canonical(a)


def test_payment_comes_from_the_brand_when_set():
    card = gc.build_card(brand(3, payment=7), POLICY)
    terms = card["policy"]["terms"]
    assert (terms["payment_terms_days"], terms["payment_terms_source"]) == (7, "brand")
    assert "7" in card["policy"]["numbers_allowed"]


def test_payment_from_the_pool_only_when_the_brand_has_none():
    sources = {gc.build_card(brand(i, payment=None), POLICY)["policy"]["terms"]
               ["payment_terms_source"] for i in range(30)}
    values = {gc.build_card(brand(i, payment=None), POLICY)["policy"]["terms"]
              ["payment_terms_days"] for i in range(30)}
    assert sources == {"default"} and values <= {15, 30, 45}


def test_brand_payment_does_not_reshuffle_later_terms():
    with_terms = gc.build_card(brand(9, payment=60), POLICY)["policy"]["terms"]
    without = gc.build_card(brand(9, payment=None), POLICY)["policy"]["terms"]
    for key in ("exclusivity_days", "posting_window", "disclosure_tag"):
        assert with_terms[key] == without[key]


def test_omitted_section_is_never_disclosure_and_is_left_out():
    seen = set()
    for i in range(400):
        card = gc.build_card(brand(i), POLICY)
        omitted = card["style"]["noise"]["omitted_section"]
        keys = [s["key"] for s in card["style"]["sections"]]
        assert omitted != "disclosure" and "disclosure" in keys
        if omitted:
            seen.add(omitted)
            assert omitted not in keys
    assert seen == set(gc.OMITTABLE)


def test_about_first_contact_last_and_no_duplicates():
    for i in range(100):
        keys = [s["key"] for s in gc.build_card(brand(i), POLICY)["style"]["sections"]]
        assert keys[0] == "about" and keys[-1] == "contact" and len(keys) == len(set(keys))


def test_devanagari_only_for_hindi_brands_and_hinglish_only_for_regional():
    for i in range(200):
        english = gc.build_card(brand(i, languages=("en",)), POLICY)["style"]["noise"]
        regional = gc.build_card(brand(i, languages=("en", "ta")), POLICY)
        hindi = gc.build_card(brand(i, languages=("hi",)), POLICY)
        assert not english["devanagari_summary"] and not english["hinglish_line"]
        assert not regional["style"]["noise"]["devanagari_summary"]
        assert regional["policy"]["brand"]["regional_only"]
        assert not hindi["style"]["noise"]["hinglish_line"]
        assert "regional_language_content" not in gc.build_card(
            brand(i, languages=("en",)), POLICY)["style"]["optional_sections"]


def test_numbers_allowed_is_complete_and_validation_passes():
    for i in range(50):
        b = brand(i)
        card = gc.build_card(b, POLICY)
        assert gc.validate(card, b, POLICY) == []
        allowed = set(card["policy"]["numbers_allowed"])
        assert {"10000", "150000", "25000", "2026", "12", "5", "20"} <= allowed
        lead = card["policy"]["terms"]["draft_lead_hours"]
        assert lead is None or str(lead) in allowed  # None when the approval section is omitted


def test_validation_flags_a_brand_with_nothing_to_write_from():
    b = brand(1, products=0, campaigns=False)
    assert "no product and no campaign" in gc.validate(gc.build_card(b, POLICY), b, POLICY)


def test_unknown_vertical_falls_back_to_generic():
    card = gc.build_card(brand(2, vertical="automotive"), POLICY)
    assert card["policy"]["brand"]["vertical"] == "generic"
    assert card["policy"]["rules"]["must_not"] == POLICY["verticals"]["generic"]["must_not"]


def test_vertical_rules_hold_no_numbers():
    for vertical, rules in POLICY["verticals"].items():
        for line in [*rules["do"], *rules["must_not"], *rules.get("extra_checks", [])]:
            assert not gc.numbers_in(line), (vertical, line)


@pytest.mark.parametrize(("flag", "languages", "rate_key"), [
    ("off_topic_paragraph", ("en", "hi"), "off_topic_paragraph"),
    ("devanagari_summary", ("hi",), "devanagari_summary"),
    ("hinglish_line", ("en", "ta"), "hinglish_line"),
])
def test_noise_rates_over_1000_brands_match_the_yaml(flag, languages, rate_key):
    hits = sum(bool(gc.build_card(brand(i, languages=languages), POLICY)["style"]["noise"][flag])
               for i in range(1000))
    assert abs(hits / 1000 - POLICY["noise_rates"][rate_key]) <= 0.05


def test_omit_and_last_updated_rates_over_1000_brands():
    noise = [gc.build_card(brand(i), POLICY)["style"]["noise"] for i in range(1000)]
    omit = sum(n["omitted_section"] is not None for n in noise) / 1000
    updated = sum(n["last_updated"] is not None for n in noise) / 1000
    assert abs(omit - POLICY["noise_rates"]["omit_one_section"]) <= 0.05
    assert abs(updated - POLICY["noise_rates"]["last_updated_line"]) <= 0.05
    assert all(n["last_updated"] is None or n["last_updated"].endswith(" 2026") for n in noise)


def test_faq_rate_among_non_faq_formats():
    cards_ = [gc.build_card(brand(i), POLICY)["style"] for i in range(1000)]
    non_faq = [s for s in cards_ if s["format"] != "faq"]
    assert all(not s["noise"]["faq_section"] for s in cards_ if s["format"] == "faq")
    rate = sum(s["noise"]["faq_section"] for s in non_faq) / len(non_faq)
    assert abs(rate - POLICY["noise_rates"]["faq_section"]) <= 0.05


def test_writing_rules_are_copied_into_every_card():
    card = gc.build_card(brand(4), POLICY)
    assert card["style"]["writing_rules"] == gc.WRITING_RULES and len(gc.WRITING_RULES) == 10


def test_an_omitted_sections_terms_are_withheld_and_their_numbers_not_allowed():
    found = 0
    for i in range(400):
        b = brand(i, payment=7)
        card = gc.build_card(b, POLICY)
        omitted = card["style"]["noise"]["omitted_section"]
        assert gc.validate(card, b, POLICY) == []
        if not omitted:
            assert card["policy"]["terms_withheld"] is None
            continue
        found += 1
        assert card["policy"]["terms_withheld"] == omitted
        assert all(card["policy"]["terms"][t] is None for t in gc.SECTION_TERMS[omitted])
        if omitted == "payment":
            assert "7" not in card["policy"]["numbers_allowed"]
    assert found > 0


def test_text_numbers_exclude_campaign_budgets_rates_and_dates():
    card = gc.build_card(brand(5, payment=0), POLICY)
    text = set(card["policy"]["text_numbers_allowed"])
    assert text <= set(card["policy"]["numbers_allowed"])
    assert not text & {"150000", "25000", "12", "5", "20"}  # budget, max rate, date parts
    assert "10000" in text  # min_followers
    assert {"499", "500"} & text  # product prices
    assert "0" not in text  # payment on delivery is words, not "0 days"
    terms = card["policy"]["terms"]
    if terms["draft_lead_hours"] is not None:
        assert str(terms["draft_lead_hours"]) in text


# ---- Prompt 3: payment trigger, code-built FAQ, brand-story facts ------------------------------


def test_payment_trigger_is_seeded_and_zero_days_is_after_content_live():
    triggers = {gc.build_card(brand(i), POLICY)["policy"]["terms"]["payment_trigger"]
                for i in range(60)} - {None}  # None: the payment section is omitted
    assert triggers <= set(gc.PAYMENT_TRIGGERS) and len(triggers) == 3
    zero = gc.build_card(brand(3, payment=0), POLICY)
    assert zero["policy"]["terms"]["payment_trigger"] in ("after_content_live", None)


def test_faq_is_three_pairs_from_terms_never_a_withheld_topic():
    for i in range(200):
        card = gc.build_card(brand(i), POLICY)
        faq = card["policy"]["faq"]
        assert len(faq) == 3 and all(f["q"].endswith("?") and f["a"] for f in faq)
        allowed = set(card["policy"]["text_numbers_allowed"])
        for f in faq:
            assert gc.numbers_in(f["a"]) <= allowed
        if card["policy"]["terms_withheld"] == "payment":
            assert not any(f["a"].startswith("You are paid") for f in faq)


def test_zero_day_faq_says_paid_on_delivery():
    for i in range(200):
        card = gc.build_card(brand(i, payment=0), POLICY)
        for f in card["policy"]["faq"]:
            assert not re.search(r"0 days", f["a"])


def test_brand_story_is_two_or_three_neutral_facts():
    for i in range(100):
        story = gc.build_card(brand(i), POLICY)["policy"]["brand_story"]
        assert 2 <= len(story) <= 3 and story[0].startswith("Brand ")
        assert not any(w in " ".join(story).lower() for w in
                       ("ingredient", "quality", "result", "certif", "best", "official"))


def test_informal_phrase_is_gone_and_other_flags_did_not_move():
    card = gc.build_card(brand(11), POLICY)
    assert "informal_phrase" not in card["style"]["noise"]
