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
    assert reading.requirements["preferred_categories"] == ["beauty"]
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
