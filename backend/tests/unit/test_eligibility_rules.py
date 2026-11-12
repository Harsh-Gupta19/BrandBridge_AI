"""The eligibility rules on plain facts: no database.

pytest tests/unit/test_eligibility_rules.py
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.models.enums import EligibilityStatus
from app.services.eligibility import (
    MIN_REVIEW_CONFIDENCE,
    AvailabilityFact,
    CampaignFacts,
    CompetitorRule,
    CreatorFacts,
    MentionFact,
    RateFact,
    Rule,
    budget_fit,
    evaluate,
    evaluate_all,
    normalise_brand,
)

BRAND = uuid4()


def creator(**overrides) -> CreatorFacts:
    base = CreatorFacts(
        creator_id=uuid4(),
        country_code="IN",
        city="Pune",
        languages=["en", "hi"],
        rates=[
            RateFact("INSTAGRAM", "REEL", Decimal("7000")),
            RateFact("INSTAGRAM", "STORY", Decimal("2500")),
            RateFact("YOUTUBE", "SHORT", Decimal("9000")),
            RateFact("YOUTUBE", "VIDEO", Decimal("25000")),
        ],
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def campaign(**overrides) -> CampaignFacts:
    base = CampaignFacts(
        campaign_id=uuid4(),
        brand_id=BRAND,
        category="food",
        geographies=["Mumbai", "Pune", "IN-MH"],
        languages=["mr", "hi"],
        platforms=["INSTAGRAM"],
        content_types=["REEL", "STORY"],
        max_rate_inr=Decimal("18000"),
        today=date(2026, 11, 2),
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def failing_rule(decisions) -> Rule | None:
    return next((d.rule for d in decisions if d.status == EligibilityStatus.FAIL), None)


def statuses(decisions) -> list[EligibilityStatus]:
    return [d.status for d in decisions]


def test_a_matching_creator_passes_with_no_decisions() -> None:
    assert evaluate(creator(), campaign()) == []


# ---- R1 geography: country and state only ----------------------------------------------------


def test_creator_in_another_state_fails_geography() -> None:
    decisions = evaluate(creator(city="Delhi"), campaign())
    assert failing_rule(decisions) == Rule.GEOGRAPHY
    assert decisions[0].detail.startswith("Delhi (IN-DL) is not in")


def test_creator_in_another_country_fails_geography() -> None:
    decisions = evaluate(creator(country_code="GB", city="London"), campaign())
    assert failing_rule(decisions) == Rule.GEOGRAPHY
    assert decisions[0].detail.startswith("GB is not in")


def test_country_wide_campaign_accepts_any_city() -> None:
    assert evaluate(creator(city="Delhi"), campaign(geographies=["IN"])) == []


def test_a_city_in_the_brief_counts_as_its_whole_state() -> None:
    # No city matching any more: the brief says Pune, so all of Maharashtra qualifies.
    assert evaluate(creator(city="Nagpur"), campaign(geographies=["Pune"])) == []
    assert evaluate(creator(city="Mumbai"), campaign(geographies=["Pune"])) == []
    decisions = evaluate(creator(city="Chennai"), campaign(geographies=["Pune"]))
    assert failing_rule(decisions) == Rule.GEOGRAPHY


def test_no_location_at_all_is_review_not_fail() -> None:
    decisions = evaluate(creator(country_code=None, city=None), campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].rule == Rule.GEOGRAPHY
    assert decisions[0].detail.startswith("No location on the profile")
    assert decisions[0].confidence < 1


def test_country_but_no_city_is_review_when_a_state_is_wanted() -> None:
    decisions = evaluate(creator(city=None), campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert "no state or city on the profile" in decisions[0].detail


def test_country_but_no_city_passes_a_country_wide_campaign() -> None:
    assert evaluate(creator(city=None), campaign(geographies=["India"])) == []


def test_city_we_cannot_place_in_a_state_is_review_not_fail() -> None:
    # 'Kolhapur' / 'Hubballi' are not in our city list; they may well be in the wanted state.
    for town, wanted in (("Kolhapur", ["Mumbai", "Pune"]), ("Hubballi", ["IN-KA"])):
        decisions = evaluate(creator(city=town), campaign(geographies=wanted))
        assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
        assert f"can't tell which state {town} is in" in decisions[0].detail


def test_unplaced_city_and_no_country_is_review() -> None:
    decisions = evaluate(creator(country_code=None, city="Kolhapur"), campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].detail.startswith("Can't tell which state Kolhapur is in")


def test_unplaced_city_in_another_country_still_fails() -> None:
    # We can't place the city, but we know the country is not the one asked for.
    decisions = evaluate(creator(country_code="US", city="Boise"), campaign())
    assert failing_rule(decisions) == Rule.GEOGRAPHY


def test_no_geography_requirement_skips_the_rule() -> None:
    assert evaluate(creator(country_code="GB", city="London"), campaign(geographies=[])) == []


def test_a_brief_we_cannot_place_skips_the_rule() -> None:
    assert evaluate(creator(city="Delhi"), campaign(geographies=["Atlantis"])) == []


def test_place_names_count_like_codes() -> None:
    # The brief reader stores 'India' / 'Maharashtra'; creator setup stores 'Pune, Maharashtra'.
    pune = creator(city="Pune, Maharashtra")
    assert evaluate(pune, campaign(geographies=["India"])) == []
    assert evaluate(pune, campaign(geographies=["Maharashtra"])) == []
    assert evaluate(pune, campaign(geographies=["IN-MH"])) == []
    assert evaluate(creator(city="Bangalore"), campaign(geographies=["Bengaluru"])) == []


def test_state_code_matches_a_city_in_that_state() -> None:
    # Seeded data: campaign wants IN-MH, creator city is just 'Nagpur'.
    assert evaluate(creator(city="Nagpur"), campaign(geographies=["IN-MH"])) == []
    decisions = evaluate(creator(city="Chennai"), campaign(geographies=["Maharashtra"]))
    assert failing_rule(decisions) == Rule.GEOGRAPHY
    assert decisions[0].detail == "Chennai (IN-TN) is not in Maharashtra"


def test_known_city_infers_india_when_country_is_missing() -> None:
    assert evaluate(creator(country_code=None, city="Pune"), campaign(geographies=["IN"])) == []


# ---- R2 / R3 platform and content type ------------------------------------------------------


def test_no_rate_card_on_the_platform_fails() -> None:
    decisions = evaluate(creator(), campaign(platforms=["BLUESKY"], content_types=[]))
    assert failing_rule(decisions) == Rule.PLATFORM


def test_no_rate_for_the_content_type_fails() -> None:
    decisions = evaluate(creator(), campaign(content_types=["CAROUSEL"]))
    assert failing_rule(decisions) == Rule.CONTENT_TYPE
    assert "CAROUSEL on INSTAGRAM" in decisions[0].detail


def test_content_type_on_another_platform_does_not_count() -> None:
    # Has a YouTube VIDEO rate but the campaign wants Instagram VIDEO.
    decisions = evaluate(creator(), campaign(content_types=["VIDEO"]))
    assert failing_rule(decisions) == Rule.CONTENT_TYPE


def test_deliverable_content_types_match_rate_cards() -> None:
    # Campaigns store INSTAGRAM_REEL; rate cards store INSTAGRAM + REEL.
    wanted = campaign(content_types=["INSTAGRAM_REEL", "INSTAGRAM_STORY"])
    assert evaluate(creator(), wanted) == []
    decisions = evaluate(creator(), campaign(content_types=["INSTAGRAM_POST"]))
    assert failing_rule(decisions) == Rule.CONTENT_TYPE
    # A YouTube deliverable is not met by an Instagram rate, and vice versa.
    both = campaign(
        platforms=["INSTAGRAM", "YOUTUBE"],
        content_types=["YOUTUBE_VIDEO"],
        max_rate_inr=Decimal("30000"),
    )
    assert evaluate(creator(), both) == []
    no_yt = creator(rates=[RateFact("INSTAGRAM", "VIDEO", Decimal("5000"))])
    assert failing_rule(evaluate(no_yt, both)) == Rule.CONTENT_TYPE


# ---- R4 language ----------------------------------------------------------------------------


def test_no_shared_language_fails() -> None:
    decisions = evaluate(creator(languages=["ta"]), campaign())
    assert failing_rule(decisions) == Rule.LANGUAGE


def test_unknown_languages_are_review() -> None:
    decisions = evaluate(creator(languages=[]), campaign())
    assert decisions[0].rule == Rule.LANGUAGE
    assert decisions[0].status == EligibilityStatus.REVIEW_REQUIRED


# ---- R5 budget: pass / REVIEW up to 25% over / FAIL ----------------------------------------


def only_reel(amount: str) -> CreatorFacts:
    return creator(rates=[RateFact("INSTAGRAM", "REEL", Decimal(amount))])


def reel_campaign(cap: str = "10000") -> CampaignFacts:
    return campaign(content_types=["INSTAGRAM_REEL"], max_rate_inr=Decimal(cap))


@pytest.mark.parametrize(
    ("ratio", "fit"),
    [
        ("0.5", 1.0), ("1", 1.0), ("1.05", 0.9), ("1.1", 0.8), ("1.2", 0.6), ("1.25", 0.5),
    ],
)
def test_budget_fit_is_a_straight_line_from_one_to_a_half(ratio: str, fit: float) -> None:
    assert budget_fit(Decimal(ratio)) == pytest.approx(fit)


def test_rate_on_or_under_the_cap_passes() -> None:
    assert evaluate(only_reel("10000"), reel_campaign()) == []
    assert evaluate(only_reel("9000"), reel_campaign()) == []


def test_rate_up_to_25_percent_over_is_review_with_confidence_one_minus_fit() -> None:
    decisions = evaluate(only_reel("11000"), reel_campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].rule == Rule.BUDGET
    assert decisions[0].detail == (
        "Asks ₹11,000 per post; campaign pays up to ₹10,000 (10% over, negotiable)"
    )
    assert decisions[0].confidence == pytest.approx(0.2)  # fit 0.8
    # 20% over was the old edge; it is now well inside the zone.
    assert evaluate(only_reel("12000"), reel_campaign())[0].confidence == pytest.approx(0.4)


def test_exactly_25_percent_over_is_still_review() -> None:
    decisions = evaluate(only_reel("12500"), reel_campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].confidence == pytest.approx(0.5)  # fit 0.5


def test_more_than_25_percent_over_fails() -> None:
    decisions = evaluate(only_reel("12501"), reel_campaign())
    assert failing_rule(decisions) == Rule.BUDGET
    decisions = evaluate(only_reel("12600"), reel_campaign())
    assert failing_rule(decisions) == Rule.BUDGET
    assert decisions[0].detail == "Asks ₹12,600 per post; campaign pays up to ₹10,000 (26% over)"


def test_a_rupee_over_is_a_flag_never_confidence_one() -> None:
    # 1 - fit is ~0.0001 here; it must stay a REVIEW, so confidence never rounds to 0 or 1.
    decisions = evaluate(only_reel("10001"), reel_campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].confidence == MIN_REVIEW_CONFIDENCE
    assert "under 1% over" in decisions[0].detail


def test_youtube_short_9000_over_8000_is_review() -> None:
    # The Build Manual's case: 12.5% over is now negotiable rather than excluded.
    decisions = evaluate(
        creator(),
        campaign(platforms=["YOUTUBE"], content_types=["SHORT"], max_rate_inr=Decimal("8000")),
    )
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].rule == Rule.BUDGET
    assert "(13% over, negotiable)" in decisions[0].detail


def test_cheapest_matching_rate_is_the_one_compared() -> None:
    # STORY is 2,500 even though REEL is 7,000; cap 5,000 is fine.
    assert evaluate(creator(), campaign(max_rate_inr=Decimal("5000"))) == []
    # Instagram Reel ₹7,000 fits; the YouTube Video at ₹25,000 is not what was asked.
    assert evaluate(creator(), campaign(content_types=["INSTAGRAM_REEL"],
                                        max_rate_inr=Decimal("8000"))) == []


def test_creator_floor_above_the_cap_fails_even_within_25_percent() -> None:
    # The creator's own minimum is their decision: no negotiation zone.
    decisions = evaluate(creator(min_rate_inr=Decimal("19000")), campaign())
    assert failing_rule(decisions) == Rule.BUDGET
    assert "Asks at least ₹19,000" in decisions[0].detail


def test_no_cap_skips_the_budget_rule() -> None:
    no_cap = campaign(content_types=["INSTAGRAM_REEL"], max_rate_inr=None)
    assert evaluate(only_reel("1000000"), no_cap) == []


def test_a_budget_review_does_not_stop_later_rules() -> None:
    # REVIEW is not a FAIL: a later FAIL (language) still excludes the creator.
    decisions = evaluate(creator(rates=[RateFact("INSTAGRAM", "REEL", Decimal("11000"))],
                                 languages=["ta"]), reel_campaign())
    assert [d.rule for d in decisions] == [Rule.LANGUAGE]


# ---- R6 creator block -------------------------------------------------------------------------


def test_excluded_category_fails_case_insensitively() -> None:
    decisions = evaluate(creator(excluded_categories=["Food"]), campaign())
    assert failing_rule(decisions) == Rule.CREATOR_BLOCK


def test_blocked_brand_and_pause_fail() -> None:
    assert failing_rule(evaluate(creator(excluded_brand_ids=[str(BRAND)]), campaign())) == (
        Rule.CREATOR_BLOCK
    )
    assert failing_rule(evaluate(creator(is_paused=True), campaign())) == Rule.CREATOR_BLOCK


# ---- R7 availability --------------------------------------------------------------------------


def test_attendance_in_another_city_without_travel_fails() -> None:
    decisions = evaluate(
        creator(city="Pune"),
        campaign(physical_attendance=True, attendance_city="Mumbai"),
    )
    assert failing_rule(decisions) == Rule.AVAILABILITY


def test_attendance_passes_when_willing_to_travel() -> None:
    assert (
        evaluate(
            creator(city="Pune", travel_willingness=True),
            campaign(physical_attendance=True, attendance_city="Mumbai"),
        )
        == []
    )


def test_attendance_city_ignores_the_state_suffix() -> None:
    assert (
        evaluate(
            creator(city="Mumbai, Maharashtra"),
            campaign(physical_attendance=True, attendance_city="Mumbai"),
        )
        == []
    )


def test_block_covering_the_campaign_dates_fails_partial_overlap_passes() -> None:
    busy = AvailabilityFact(date(2026, 11, 1), date(2026, 12, 31), "BUSY")
    window = campaign(starts_on=date(2026, 11, 10), ends_on=date(2026, 11, 30))
    assert failing_rule(evaluate(creator(availability=[busy]), window)) == Rule.AVAILABILITY
    partial = AvailabilityFact(date(2026, 11, 20), date(2026, 12, 31), "AWAY")
    assert evaluate(creator(availability=[partial]), window) == []
    free = AvailabilityFact(date(2026, 11, 1), date(2026, 12, 31), "AVAILABLE")
    assert evaluate(creator(availability=[free]), window) == []


# ---- no follower rule -----------------------------------------------------------------------


def test_there_is_no_follower_rule() -> None:
    assert "FOLLOWERS" not in {r.value for r in Rule}


# ---- R9 competitor ----------------------------------------------------------------------------

HALDIRAM = CompetitorRule(
    label="Haldiram's",
    names=frozenset({"haldirams", "haldiramofficial"}),
    association="PAID_ONLY",
    lookback_days=180,
    action="EXCLUDE",
)


def mention(entity: str, when: date, association: str) -> MentionFact:
    return MentionFact(entity, datetime.combine(when, datetime.min.time(), UTC), association)


def test_recent_paid_competitor_post_with_exclude_fails() -> None:
    paid = mention("@haldiram_official", date(2026, 9, 1), "SPONSORED")
    decisions = evaluate(creator(mentions=[paid]), campaign(competitors=[HALDIRAM]))
    assert failing_rule(decisions) == Rule.COMPETITOR
    assert "1 paid post(s) for Haldiram's" in decisions[0].detail


def test_paid_post_outside_lookback_is_ignored() -> None:
    old = mention("@haldiram_official", date(2025, 1, 1), "SPONSORED")
    assert evaluate(creator(mentions=[old]), campaign(competitors=[HALDIRAM])) == []


def test_flag_action_and_organic_mentions_are_review_never_fail() -> None:
    flag = CompetitorRule("Haldiram's", HALDIRAM.names, "PAID_ONLY", 180, "FLAG")
    paid = mention("@haldirams", date(2026, 10, 1), "SPONSORED")
    decisions = evaluate(creator(mentions=[paid]), campaign(competitors=[flag]))
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]

    organic = mention("@haldirams", date(2026, 10, 1), "ORGANIC")
    # PAID_ONLY ignores organic mentions entirely ...
    assert evaluate(creator(mentions=[organic]), campaign(competitors=[HALDIRAM])) == []
    # ... ANY_MENTION flags them for a person, even with action EXCLUDE.
    any_mention = CompetitorRule("Haldiram's", HALDIRAM.names, "ANY_MENTION", 180, "EXCLUDE")
    decisions = evaluate(creator(mentions=[organic]), campaign(competitors=[any_mention]))
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]


def test_normalise_brand_matches_handles_and_names() -> None:
    assert normalise_brand("@Haldiram_Official") == "haldiramofficial"
    assert normalise_brand("Haldiram's") == "haldiram's"
    assert normalise_brand(" aurum.foods ") == "aurumfoods"


# ---- the first FAIL wins, the result aggregates -------------------------------------------------


def test_first_failing_rule_is_the_only_decision() -> None:
    decisions = evaluate(creator(city="Delhi", languages=["ta"], is_paused=True), campaign())
    assert [d.rule for d in decisions] == [Rule.GEOGRAPHY]


def test_review_flags_from_several_rules_are_all_kept() -> None:
    decisions = evaluate(
        creator(city=None, rates=[RateFact("INSTAGRAM", "REEL", Decimal("11000"))]),
        reel_campaign(),
    )
    assert [d.rule for d in decisions] == [Rule.GEOGRAPHY, Rule.BUDGET]
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED] * 2


def test_evaluate_all_groups_pass_review_and_excluded() -> None:
    passing = creator()
    flagged = creator(city=None)
    out = creator(city="Delhi")
    result = evaluate_all([passing, flagged, out], campaign())
    assert result.passing == {passing.creator_id}
    assert result.review_required == {flagged.creator_id}
    assert result.excluded == {out.creator_id}
    assert result.counts_by_rule() == {"GEOGRAPHY": 1}
    assert result.rule_version == "eligibility-v2"
