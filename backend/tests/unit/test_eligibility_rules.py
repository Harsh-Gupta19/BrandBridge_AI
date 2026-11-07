"""The eligibility rules on plain facts: no database.

pytest tests/unit/test_eligibility_rules.py
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from app.models.enums import EligibilityStatus
from app.services.eligibility import (
    AvailabilityFact,
    CampaignFacts,
    CompetitorRule,
    CreatorFacts,
    MentionFact,
    RateFact,
    Rule,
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
        followers_by_platform={"INSTAGRAM": 24000, "YOUTUBE": 8000},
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
        min_followers=20000,
        today=date(2026, 11, 2),
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def failing_rule(decisions) -> Rule | None:
    return next((d.rule for d in decisions if d.status == EligibilityStatus.FAIL), None)


def test_a_matching_creator_passes_with_no_decisions() -> None:
    assert evaluate(creator(), campaign()) == []


# ---- R1 geography ------------------------------------------------------------------------


def test_city_outside_the_requested_state_fails_geography() -> None:
    decisions = evaluate(creator(city="Delhi"), campaign())
    assert failing_rule(decisions) == Rule.GEOGRAPHY
    assert "Delhi, IN is not in" in decisions[0].detail


def test_country_wide_campaign_accepts_any_city() -> None:
    assert evaluate(creator(city="Delhi"), campaign(geographies=["IN"])) == []


def test_right_country_unknown_city_is_review_not_fail() -> None:
    decisions = evaluate(creator(city=None), campaign())
    assert [d.status for d in decisions] == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].rule == Rule.GEOGRAPHY
    assert decisions[0].confidence < 1


def test_no_location_at_all_is_review() -> None:
    decisions = evaluate(creator(country_code=None, city=None), campaign())
    assert decisions[0].status == EligibilityStatus.REVIEW_REQUIRED


def test_no_geography_requirement_skips_the_rule() -> None:
    assert evaluate(creator(country_code="GB", city="London"), campaign(geographies=[])) == []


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


# ---- R4 language ----------------------------------------------------------------------------


def test_no_shared_language_fails() -> None:
    decisions = evaluate(creator(languages=["ta"]), campaign())
    assert failing_rule(decisions) == Rule.LANGUAGE


def test_unknown_languages_are_review() -> None:
    decisions = evaluate(creator(languages=[]), campaign())
    assert decisions[0].rule == Rule.LANGUAGE
    assert decisions[0].status == EligibilityStatus.REVIEW_REQUIRED


# ---- R5 budget (the Build Manual's done-when case) -------------------------------------------


def test_youtube_short_over_budget_records_9000_over_8000() -> None:
    decisions = evaluate(
        creator(followers_by_platform={"YOUTUBE": 50000}),
        campaign(platforms=["YOUTUBE"], content_types=["SHORT"], max_rate_inr=Decimal("8000")),
    )
    assert failing_rule(decisions) == Rule.BUDGET
    assert decisions[0].detail == "9,000 > 8,000"


def test_cheapest_matching_rate_within_budget_passes() -> None:
    # STORY is 2,500 even though REEL is 7,000; cap 5,000 is fine.
    assert evaluate(creator(), campaign(max_rate_inr=Decimal("5000"))) == []


def test_creator_floor_above_budget_fails() -> None:
    decisions = evaluate(creator(min_rate_inr=Decimal("20000")), campaign())
    assert failing_rule(decisions) == Rule.BUDGET
    assert "Asks at least ₹20,000" in decisions[0].detail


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


def test_block_covering_the_campaign_dates_fails_partial_overlap_passes() -> None:
    busy = AvailabilityFact(date(2026, 11, 1), date(2026, 12, 31), "BUSY")
    window = campaign(starts_on=date(2026, 11, 10), ends_on=date(2026, 11, 30))
    assert failing_rule(evaluate(creator(availability=[busy]), window)) == Rule.AVAILABILITY
    partial = AvailabilityFact(date(2026, 11, 20), date(2026, 12, 31), "AWAY")
    assert evaluate(creator(availability=[partial]), window) == []
    free = AvailabilityFact(date(2026, 11, 1), date(2026, 12, 31), "AVAILABLE")
    assert evaluate(creator(availability=[free]), window) == []


# ---- R8 followers ----------------------------------------------------------------------------


def test_too_few_followers_on_the_required_platform_fails() -> None:
    decisions = evaluate(creator(followers_by_platform={"INSTAGRAM": 12000}), campaign())
    assert failing_rule(decisions) == Rule.FOLLOWERS
    assert decisions[0].detail == "12,000 < 20,000"


def test_followers_on_another_platform_do_not_count() -> None:
    decisions = evaluate(creator(followers_by_platform={"YOUTUBE": 90000}), campaign())
    assert decisions[0].rule == Rule.FOLLOWERS
    assert decisions[0].status == EligibilityStatus.REVIEW_REQUIRED  # no Instagram number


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
    assert [d.status for d in decisions] == [EligibilityStatus.REVIEW_REQUIRED]

    organic = mention("@haldirams", date(2026, 10, 1), "ORGANIC")
    # PAID_ONLY ignores organic mentions entirely ...
    assert evaluate(creator(mentions=[organic]), campaign(competitors=[HALDIRAM])) == []
    # ... ANY_MENTION flags them for a person, even with action EXCLUDE.
    any_mention = CompetitorRule("Haldiram's", HALDIRAM.names, "ANY_MENTION", 180, "EXCLUDE")
    decisions = evaluate(creator(mentions=[organic]), campaign(competitors=[any_mention]))
    assert [d.status for d in decisions] == [EligibilityStatus.REVIEW_REQUIRED]


def test_normalise_brand_matches_handles_and_names() -> None:
    assert normalise_brand("@Haldiram_Official") == "haldiramofficial"
    assert normalise_brand("Haldiram's") == "haldiram's"
    assert normalise_brand(" aurum.foods ") == "aurumfoods"


# ---- the first FAIL wins, the result aggregates -------------------------------------------------


def test_first_failing_rule_is_the_only_decision() -> None:
    decisions = evaluate(creator(city="Delhi", languages=["ta"], is_paused=True), campaign())
    assert [d.rule for d in decisions] == [Rule.GEOGRAPHY]


def test_evaluate_all_groups_pass_review_and_excluded() -> None:
    passing = creator()
    flagged = creator(city=None)
    out = creator(city="Delhi")
    result = evaluate_all([passing, flagged, out], campaign())
    assert result.passing == {passing.creator_id}
    assert result.review_required == {flagged.creator_id}
    assert result.excluded == {out.creator_id}
    assert result.counts_by_rule() == {"GEOGRAPHY": 1}


# ---- names as well as codes (what the brief reader and creator setup store) -------------------


def test_place_names_count_like_codes() -> None:
    # The brief reader stores 'India' / 'Maharashtra'; creator setup stores 'Pune, Maharashtra'.
    pune = creator(city="Pune, Maharashtra")
    assert evaluate(pune, campaign(geographies=["India"])) == []
    assert evaluate(pune, campaign(geographies=["Maharashtra"])) == []
    assert evaluate(pune, campaign(geographies=["Pune"])) == []
    assert evaluate(creator(city="Bangalore"), campaign(geographies=["Bengaluru"])) == []


def test_state_code_matches_a_city_in_that_state() -> None:
    # Seeded data: campaign wants IN-MH, creator city is just 'Nagpur'.
    assert evaluate(creator(city="Nagpur"), campaign(geographies=["IN-MH"])) == []
    decisions = evaluate(creator(city="Chennai"), campaign(geographies=["Maharashtra"]))
    assert failing_rule(decisions) == Rule.GEOGRAPHY
    assert "Chennai, IN is not in Maharashtra" in decisions[0].detail


def test_city_we_cannot_place_in_a_state_is_review_not_fail() -> None:
    decisions = evaluate(creator(city="Hubballi"), campaign(geographies=["IN-KA"]))
    assert [d.status for d in decisions] == [EligibilityStatus.REVIEW_REQUIRED]


def test_known_city_infers_india_when_country_is_missing() -> None:
    assert evaluate(creator(country_code=None, city="Pune"), campaign(geographies=["IN"])) == []


def test_deliverable_content_types_match_rate_cards() -> None:
    # Campaigns store INSTAGRAM_REEL; rate cards store INSTAGRAM + REEL.
    wanted = campaign(content_types=["INSTAGRAM_REEL", "INSTAGRAM_STORY"])
    assert evaluate(creator(), wanted) == []
    decisions = evaluate(creator(), campaign(content_types=["INSTAGRAM_POST"]))
    assert failing_rule(decisions) == Rule.CONTENT_TYPE
    # A YouTube deliverable is not met by an Instagram rate, and vice versa.
    both = campaign(platforms=["INSTAGRAM", "YOUTUBE"], content_types=["YOUTUBE_VIDEO"],
                    max_rate_inr=Decimal("30000"))
    assert evaluate(creator(), both) == []
    no_yt = creator(rates=[RateFact("INSTAGRAM", "VIDEO", Decimal("5000"))])
    assert failing_rule(evaluate(no_yt, both)) == Rule.CONTENT_TYPE


def test_budget_uses_the_rate_of_the_deliverable_asked_for() -> None:
    # Instagram Reel ₹7,000 fits; the YouTube Video at ₹25,000 is not what was asked.
    assert evaluate(creator(), campaign(content_types=["INSTAGRAM_REEL"],
                                        max_rate_inr=Decimal("8000"))) == []


def test_attendance_city_ignores_the_state_suffix() -> None:
    assert (
        evaluate(
            creator(city="Mumbai, Maharashtra"),
            campaign(physical_attendance=True, attendance_city="Mumbai"),
        )
        == []
    )


def test_unplaced_town_is_review_when_the_campaign_also_wants_a_state() -> None:
    # 'Kolhapur' is not in our city list; it may well be in Maharashtra, so don't exclude.
    decisions = evaluate(creator(city="Kolhapur"), campaign(geographies=["Mumbai", "IN-MH"]))
    assert [d.status for d in decisions] == [EligibilityStatus.REVIEW_REQUIRED]
    # With only cities asked for, a different city is a clear miss.
    decisions = evaluate(creator(city="Kolhapur"), campaign(geographies=["Mumbai", "Pune"]))
    assert failing_rule(decisions) == Rule.GEOGRAPHY
