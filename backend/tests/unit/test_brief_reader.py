"""Deterministic brief reading (app/services/brief_reader.py), mirrored by the frontend mock."""

from datetime import date
from uuid import uuid4

from app.services.brief_reader import KnownCompetitor, read_brief

TODAY = date(2026, 10, 15)
HALDIRAM = KnownCompetitor(uuid4(), "Haldiram's", ["haldirams", "haldiram"])

BRIEF = (
    "Launching our ragi chips in Mumbai and Pune for Diwali. Budget ₹2–3 lakh, max 18k per "
    "creator. 3 Reels and 2 stories, Marathi or Hindi preferred, at least 20k followers, "
    "25-35 year olds. No miracle claims. 30 days exclusivity against other millet brands. "
    "Nothing like Haldiram ads."
)


def confidence(reading, name):
    return next(e.confidence for e in reading.extraction if e.field == name)


def test_reads_every_field_with_its_words():
    reading = read_brief(BRIEF, competitors=[HALDIRAM], today=TODAY)
    req = reading.requirements

    assert reading.objective == "LAUNCH"
    assert (reading.budget_min, reading.budget_max) == (200_000, 300_000)
    assert (reading.starts_on, reading.ends_on) == (date(2026, 10, 20), date(2026, 11, 10))
    assert req["content_types"] == ["INSTAGRAM_REEL", "INSTAGRAM_STORY"]
    assert req["platforms"] == ["INSTAGRAM"]  # implied by "Reels"
    assert req["geographies"] == ["Mumbai", "Pune"]
    assert (req["target_age_min"], req["target_age_max"]) == (25, 35)
    assert req["languages"] == ["hi", "mr"]
    assert req["min_followers"] == 20_000
    assert req["max_rate_inr"] == 18_000
    assert req["mandatory_constraints"] == ["No miracle claims"]
    assert (req["exclusivity_days"], req["exclusivity_scope"]) == (30, "millet brands")
    assert reading.competitor_ids == [HALDIRAM.id]

    spans = {e.field: e.source_span for e in reading.extraction}
    assert spans["budget"] == "₹2–3 lakh"
    assert spans["max_rate"] == "max 18k per creator"
    # "preferred" is a preference, not a rule: the brand is asked to check it.
    assert confidence(reading, "languages") < 0.85


def test_a_vague_brief_falls_back_to_defaults_and_asks_to_check():
    reading = read_brief(
        "We want creators to talk about our product to people all over.",
        product_category="skincare",
        today=TODAY,
    )
    assert reading.objective is None and reading.budget_max is None
    assert reading.requirements["geographies"] == ["India"]
    assert reading.requirements["languages"] == ["en"]
    # No category words: the product's category decides.
    assert reading.requirements["preferred_categories"] == ["beauty_and_personal_care__skincare"]
    assert all(e.source_span is None for e in reading.extraction if e.field != "objective")
    assert confidence(reading, "budget") < 0.85


def test_date_ranges_ticked_deliverables_and_hedged_budgets():
    reading = read_brief(
        "Sales push 28 Oct to 3 Nov, budget around 3 lakh for YouTube creators.",
        platforms=["YOUTUBE"],
        deliverables=["YOUTUBE_SHORT"],
        today=TODAY,
    )
    assert (reading.starts_on, reading.ends_on) == (date(2026, 10, 28), date(2026, 11, 3))
    assert reading.budget_max == 300_000 and confidence(reading, "budget") == 0.7
    assert reading.requirements["content_types"] == ["YOUTUBE_SHORT"]
    assert confidence(reading, "platforms") == 0.95


def test_an_age_range_needs_an_age_word():
    reading = read_brief("Run it 20 to 30 November in Delhi.", today=TODAY)
    assert reading.requirements["target_age_min"] is None
    assert (reading.starts_on, reading.ends_on) == (date(2026, 11, 20), date(2026, 11, 30))


def test_rs_and_inr_count_only_as_words_of_their_own():
    # "creators 50" and "offers 20" are not ₹50 and ₹20.
    assert (
        read_brief("We want 5 creators 50 seconds Reels in Pune.", today=TODAY).budget_max is None
    )
    assert read_brief("Our offers 20 percent off.", today=TODAY).budget_max is None
    reading = read_brief("Budget Rs. 50k, max Rs 5,000 per creator.", today=TODAY)
    assert (reading.budget_max, reading.requirements["max_rate_inr"]) == (50_000, 5_000)
    assert read_brief("Budget: INR 75,000. Reels only.", today=TODAY).budget_max == 75_000


def test_dates_are_upcoming_and_a_range_can_cross_the_new_year():
    crossing = read_brief("New year push 28 Dec to 5 Jan in Mumbai.", today=TODAY)
    assert (crossing.starts_on, crossing.ends_on) == (date(2026, 12, 28), date(2027, 1, 5))
    # Already past this year: next year's.
    past = read_brief("Sale from 1 to 10 August.", today=TODAY)
    assert (past.starts_on, past.ends_on) == (date(2027, 8, 1), date(2027, 8, 10))
    march = read_brief("Summer drive in March.", today=TODAY)
    assert (march.starts_on, march.ends_on) == (date(2027, 3, 1), date(2027, 3, 31))
    # The current month and Diwali still ahead stay this year.
    assert read_brief("Run it in October.", today=TODAY).starts_on == date(2026, 10, 1)
    assert read_brief("Diwali push.", today=TODAY).starts_on == date(2026, 10, 20)
    assert read_brief("Diwali push.", today=date(2026, 12, 1)).starts_on == date(2027, 10, 20)


def test_a_budget_range_keeps_both_ends_and_max_is_the_upper_one():
    for brief in (
        "Budget is 60000 to 90000 rupees in total.",
        "Budget 60k-90k for Reels.",
        "We can spend between 60,000 and 90,000 on this.",
        "Total ₹60k–₹90k, Instagram only.",
        "Rs 60,000 to Rs 90,000 overall.",
    ):
        reading = read_brief(brief, today=TODAY)
        assert (reading.budget_min, reading.budget_max) == (60_000, 90_000), brief
        assert confidence(reading, "budget") == 0.93
    # never "up to 60000" from the first number of a range
    assert read_brief("Budget is 60000 to 90000.", today=TODAY).budget_max == 90_000


def test_numbers_that_are_not_a_budget_range_stay_out():
    reading = read_brief("Creators with 60k-90k followers, aged 18 to 30, budget ₹50,000.",
                         today=TODAY)
    assert (reading.budget_min, reading.budget_max) == (None, 50_000)
    dated = read_brief("Budget 2 lakh. Runs 1 to 20 November 2026 to 31 December.", today=TODAY)
    assert (dated.budget_min, dated.budget_max) == (None, 200_000)
    fee = read_brief("Pay 10k-15k per creator.", today=TODAY)
    assert fee.budget_min is None and fee.requirements["max_rate_inr"] == 15_000


def test_sales_words_suggest_sales_and_an_affiliate_deal():
    for words in ("discount code", "promo code", "coupon", "buy now", "shop now", "per sale"):
        reading = read_brief(f"Launching our serum in Pune. Creators share a {words} link.",
                             today=TODAY)
        assert reading.objective == "SALES", words
        assert confidence(reading, "objective") < 0.85  # a suggestion the brand checks on D08
        assert reading.collaboration_model_suggestion["value"] == "AFFILIATE", words
    plain = read_brief("Launching our serum in Pune.", today=TODAY)
    assert plain.objective == "LAUNCH" and plain.collaboration_model_suggestion is None


def test_a_stated_objective_and_a_stated_deal_type_win_over_the_sales_words():
    reading = read_brief("Our goal is awareness. Use promo code GLOW10.", today=TODAY)
    assert reading.objective == "AWARENESS" and confidence(reading, "objective") >= 0.85
    assert reading.collaboration_model_suggestion["value"] == "AFFILIATE"
    paid = read_brief("Paid partnership, shop now link in bio.", today=TODAY)
    assert paid.collaboration_model_suggestion == {"value": "PAID",
                                                   "source_span": "Paid partnership"}
    gifted = read_brief("Gifting campaign with coupon codes.", today=TODAY)
    assert gifted.collaboration_model_suggestion["value"] == "GIFTING"


def test_intent_words_still_count_next_to_the_sales_words():
    from app.services.brief_reader import read_intents

    words = {"inspire": ["inspire"], "inform": ["tutorial"]}
    assert read_intents("A tutorial with a discount code to inspire people", words) == {
        "inspire": ["inspire"], "inform": ["tutorial"]}


def test_carousels_long_videos_and_live_streams_are_read():
    reading = read_brief(
        "Two carousel posts and one long video on YouTube, plus a YouTube live stream in Pune.",
        today=TODAY,
    )
    assert reading.requirements["content_types"] == [
        "INSTAGRAM_CAROUSEL", "YOUTUBE_VIDEO", "YOUTUBE_LIVE",
    ]
    assert {"content_type": "INSTAGRAM_CAROUSEL", "count": 2} in reading.deliverable_suggestions


def test_content_that_must_go_live_is_not_a_live_stream():
    reading = read_brief("Reels must go live between 12 and 26 October in Mumbai.", today=TODAY)
    assert "YOUTUBE_LIVE" not in reading.requirements["content_types"]
