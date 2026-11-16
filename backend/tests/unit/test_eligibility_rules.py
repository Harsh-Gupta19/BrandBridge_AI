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
    follower_floor,
    normalise_brand,
    stretch_limit,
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


# ---- R5 budget: budget_stretch_v2 (pass / REVIEW up to the stretch limit / FAIL) ------------
# PROVISIONAL block: written to the spec because r5_tests_replacement.py was not provided.


def only_reel(amount: str) -> CreatorFacts:
    return creator(rates=[RateFact("INSTAGRAM", "REEL", Decimal(amount))])


def reel_campaign(cap: str = "10000") -> CampaignFacts:
    return campaign(content_types=["INSTAGRAM_REEL"], max_rate_inr=Decimal(cap))


def test_stretch_limit_is_re_exported_from_eligibility() -> None:
    assert stretch_limit(Decimal("10000")) == Decimal("25000")
    assert stretch_limit(Decimal("18000")) == Decimal("38000")


@pytest.mark.parametrize(
    ("rate", "fit"),
    [
        ("5000", 1.0),
        ("10000", 1.0),
        ("11000", 0.9666667),
        ("17500", 0.75),
        ("25000", 0.5),
        ("25001", 0.0),
    ],
)
def test_budget_fit_takes_rate_and_budget(rate: str, fit: float) -> None:
    assert budget_fit(Decimal(rate), Decimal("10000")) == pytest.approx(fit)


def test_rate_on_or_under_the_cap_passes() -> None:
    assert evaluate(only_reel("10000"), reel_campaign()) == []
    assert evaluate(only_reel("9000"), reel_campaign()) == []
    assert evaluate(only_reel("1"), reel_campaign()) == []  # no lower bound


def test_rate_within_the_stretch_is_review_with_confidence_one_minus_fit() -> None:
    decisions = evaluate(only_reel("11000"), reel_campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].rule == Rule.BUDGET
    assert decisions[0].detail == (
        "Asks ₹11,000 per post; campaign pays up to ₹10,000 (10% over, negotiable)"
    )
    # 1 - fit = 0.033, floored at MIN_REVIEW_CONFIDENCE; 17,500 (fit 0.75) is above the floor.
    assert decisions[0].confidence == MIN_REVIEW_CONFIDENCE
    assert evaluate(only_reel("17500"), reel_campaign())[0].confidence == pytest.approx(0.25)
    # 25% over used to be the edge; it is now well inside the 10,000 -> 25,000 stretch.
    assert statuses(evaluate(only_reel("12600"), reel_campaign())) == [
        EligibilityStatus.REVIEW_REQUIRED
    ]


def test_exactly_at_the_stretch_limit_is_still_review() -> None:
    decisions = evaluate(only_reel("25000"), reel_campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].confidence == pytest.approx(0.5)  # fit 0.5


def test_above_the_stretch_limit_fails_and_names_the_limit() -> None:
    assert failing_rule(evaluate(only_reel("25001"), reel_campaign())) == Rule.BUDGET
    decisions = evaluate(only_reel("26000"), reel_campaign())
    assert failing_rule(decisions) == Rule.BUDGET
    assert decisions[0].detail == (
        "Asks ₹26,000 per post; campaign pays up to ₹10,000 (160% over; stretch limit ₹25,000)"
    )


@pytest.mark.parametrize(
    ("cap", "inside", "outside"),
    [("1000", "5000", "5100"), ("100000", "150000", "151000")],
)
def test_small_budgets_stretch_more_than_large_ones(cap: str, inside: str, outside: str) -> None:
    # 1,000 may stretch to 5,000 (+400%); 1,00,000 only to 1,50,000 (+50%).
    assert statuses(evaluate(only_reel(inside), reel_campaign(cap))) == [
        EligibilityStatus.REVIEW_REQUIRED
    ]
    assert failing_rule(evaluate(only_reel(outside), reel_campaign(cap))) == Rule.BUDGET


def test_a_rupee_over_is_a_flag_never_confidence_one() -> None:
    # 1 - fit rounds to 0 here; it must stay a REVIEW with the minimum confidence.
    decisions = evaluate(only_reel("10001"), reel_campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].confidence == MIN_REVIEW_CONFIDENCE
    assert "under 1% over" in decisions[0].detail


def test_youtube_short_9000_over_8000_is_review_rounded_half_up() -> None:
    decisions = evaluate(
        creator(),
        campaign(platforms=["YOUTUBE"], content_types=["SHORT"], max_rate_inr=Decimal("8000")),
    )
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].rule == Rule.BUDGET
    assert "(13% over, negotiable)" in decisions[0].detail  # 12.5% -> 13%


def test_cheapest_matching_rate_is_the_one_compared() -> None:
    # STORY is 2,500 even though REEL is 7,000; cap 5,000 is fine.
    assert evaluate(creator(), campaign(max_rate_inr=Decimal("5000"))) == []
    # Instagram Reel ₹7,000 fits; the YouTube Video at ₹25,000 is not what was asked.
    assert (
        evaluate(
            creator(), campaign(content_types=["INSTAGRAM_REEL"], max_rate_inr=Decimal("8000"))
        )
        == []
    )


def test_creator_minimum_above_the_cap_is_review_within_the_stretch() -> None:
    # The ask is max(cheapest rate 2,500, minimum 19,000): the minimum drives it.
    decisions = evaluate(creator(min_rate_inr=Decimal("19000")), campaign())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].rule == Rule.BUDGET
    assert decisions[0].detail == (
        "Asks at least ₹19,000; campaign pays up to ₹18,000 (6% over, negotiable)"
    )
    assert decisions[0].confidence == pytest.approx(
        max(MIN_REVIEW_CONFIDENCE, round(1 - budget_fit(Decimal("19000"), Decimal("18000")), 3))
    )


def test_creator_minimum_above_the_stretch_limit_fails() -> None:
    decisions = evaluate(creator(min_rate_inr=Decimal("39000")), campaign())  # limit 38,000
    assert failing_rule(decisions) == Rule.BUDGET
    assert decisions[0].detail == (
        "Asks at least ₹39,000; campaign pays up to ₹18,000 (117% over; stretch limit ₹38,000)"
    )


def test_creator_minimum_at_or_under_the_cap_passes() -> None:
    assert evaluate(creator(min_rate_inr=Decimal("18000")), campaign()) == []


def test_rate_above_the_minimum_is_the_ask() -> None:
    reel = creator(
        rates=[RateFact("INSTAGRAM", "REEL", Decimal("11000"))], min_rate_inr=Decimal("5000")
    )
    decisions = evaluate(reel, reel_campaign())
    assert decisions[0].detail == (
        "Asks ₹11,000 per post; campaign pays up to ₹10,000 (10% over, negotiable)"
    )


def test_no_cap_skips_the_budget_rule() -> None:
    no_cap = campaign(content_types=["INSTAGRAM_REEL"], max_rate_inr=None)
    assert evaluate(only_reel("1000000"), no_cap) == []


def test_a_budget_review_does_not_stop_later_rules() -> None:
    # REVIEW is not a FAIL: a later FAIL (language) still excludes the creator.
    decisions = evaluate(
        creator(rates=[RateFact("INSTAGRAM", "REEL", Decimal("11000"))], languages=["ta"]),
        reel_campaign(),
    )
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


# ---- R8 followers: follower_floor_v1 (pass / REVIEW down to the floor / FAIL) ---------------
# PROVISIONAL block: written to the spec because followers_tests_block.py was not provided.


def with_followers(**followers: int) -> CreatorFacts:
    return creator(followers=dict(followers))


def wants(minimum: int | None = 20000, **overrides) -> CampaignFacts:
    return campaign(min_followers=minimum, **overrides)


def test_follower_floor_is_re_exported_from_eligibility() -> None:
    assert follower_floor(20000) == 9800
    assert Rule.FOLLOWERS.value == "FOLLOWERS"


def test_no_minimum_or_zero_skips_the_follower_rule() -> None:
    assert evaluate(with_followers(INSTAGRAM=1), wants(None)) == []
    assert evaluate(with_followers(INSTAGRAM=1), wants(0)) == []
    assert evaluate(creator(), wants(None)) == []


def test_at_or_above_the_minimum_passes_with_no_upper_bound() -> None:
    assert evaluate(with_followers(INSTAGRAM=20000), wants()) == []
    assert evaluate(with_followers(INSTAGRAM=50_000_000), wants()) == []


def test_between_floor_and_minimum_is_review_with_confidence_one_minus_fit() -> None:
    decisions = evaluate(with_followers(INSTAGRAM=15000), wants())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].rule == Rule.FOLLOWERS
    assert decisions[0].detail == (
        "15,000 followers on INSTAGRAM; campaign wants at least 20,000 (25% under, review)"
    )
    assert decisions[0].confidence == pytest.approx(0.245)  # 1 - 0.754902
    at_floor = evaluate(with_followers(INSTAGRAM=9800), wants())
    assert statuses(at_floor) == [EligibilityStatus.REVIEW_REQUIRED]
    assert at_floor[0].confidence == pytest.approx(0.5)


def test_one_follower_short_is_a_flag_with_the_minimum_confidence() -> None:
    decisions = evaluate(with_followers(INSTAGRAM=19999), wants())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].confidence == MIN_REVIEW_CONFIDENCE


def test_below_the_floor_fails_and_names_the_floor() -> None:
    assert failing_rule(evaluate(with_followers(INSTAGRAM=9799), wants())) == Rule.FOLLOWERS
    decisions = evaluate(with_followers(INSTAGRAM=5000), wants())
    assert failing_rule(decisions) == Rule.FOLLOWERS
    assert decisions[0].detail == (
        "5,000 followers on INSTAGRAM; campaign wants at least 20,000 (75% under; floor 9,800)"
    )


def test_missing_count_is_review_never_fail() -> None:
    decisions = evaluate(creator(), wants())
    assert statuses(decisions) == [EligibilityStatus.REVIEW_REQUIRED]
    assert decisions[0].rule == Rule.FOLLOWERS
    assert decisions[0].detail == "No follower count on INSTAGRAM; campaign wants at least 20,000"
    assert decisions[0].confidence == 0.5  # what the other rules use for missing data


def test_only_campaign_platforms_count() -> None:
    decisions = evaluate(with_followers(YOUTUBE=900000), wants())
    assert decisions[0].detail.startswith("No follower count on INSTAGRAM")


def test_the_largest_campaign_platform_is_used_and_named() -> None:
    both = campaign(min_followers=20000, platforms=["INSTAGRAM", "YOUTUBE"], content_types=[])
    decisions = evaluate(with_followers(INSTAGRAM=5000, YOUTUBE=15000), both)
    assert decisions[0].detail.startswith("15,000 followers on YOUTUBE;")
    assert evaluate(with_followers(INSTAGRAM=5000, YOUTUBE=25000), both) == []


def test_followers_run_after_content_type_and_before_language() -> None:
    # A content-type FAIL wins over followers; a follower FAIL wins over language.
    no_reel = creator(rates=[RateFact("INSTAGRAM", "POST", Decimal("100"))], followers={})
    assert failing_rule(evaluate(no_reel, wants(content_types=["REEL"]))) == Rule.CONTENT_TYPE
    small = creator(followers={"INSTAGRAM": 10}, languages=["ta"])
    assert failing_rule(evaluate(small, wants())) == Rule.FOLLOWERS
    flagged = creator(followers={"INSTAGRAM": 15000}, languages=["ta"])
    assert [d.rule for d in evaluate(flagged, wants())] == [Rule.LANGUAGE]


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
    assert result.rule_version == "eligibility-v4"


# ---- shared vocabulary (eligibility-v4) -----------------------------------------------------


def test_r3_equivalent_formats_satisfy_a_deliverable() -> None:
    # INSTAGRAM_POST is met by a CAROUSEL rate; YOUTUBE_LONG_FORM means YOUTUBE_VIDEO.
    carousel_only = creator(rates=[RateFact("INSTAGRAM", "CAROUSEL", Decimal("4500"))])
    assert evaluate(carousel_only, campaign(content_types=["INSTAGRAM_POST"])) == []
    long_form = campaign(
        platforms=["YOUTUBE"], content_types=["YOUTUBE_LONG_FORM"], max_rate_inr=Decimal("30000")
    )
    assert evaluate(creator(), long_form) == []
    shorts = campaign(platforms=["YOUTUBE"], content_types=["YOUTUBE_SHORTS"])
    assert evaluate(creator(), shorts) == []
    # ...but a Reel-only creator still fails an INSTAGRAM_POST brief.
    reel_only = creator(rates=[RateFact("INSTAGRAM", "REEL", Decimal("7000"))])
    assert failing_rule(evaluate(reel_only, campaign(content_types=["INSTAGRAM_POST"]))) == (
        Rule.CONTENT_TYPE
    )


def test_r6_sensitive_tags_block_regardless_of_spelling() -> None:
    teetotal = creator(excluded_categories=["alcohol"])  # typed lower-case in setup
    beer = campaign(category="food", sensitive_tags=frozenset({"Alcohol"}))
    decisions = evaluate(teetotal, beer)
    assert failing_rule(decisions) == Rule.CREATOR_BLOCK
    assert decisions[0].detail == "Creator does not take Alcohol campaigns"
    # The same creator is fine with a plain food campaign.
    assert evaluate(teetotal, campaign(category="food")) == []


def test_r6_checks_preferred_categories_and_aliases() -> None:
    no_health = creator(excluded_categories=["Health"])
    wants = campaign(category=None, preferred_categories=["nutrition"])
    assert failing_rule(evaluate(no_health, wants)) == Rule.CREATOR_BLOCK
    assert evaluate(no_health, campaign(category="travel")) == []


def test_campaign_facts_carry_sensitive_tags_from_product_and_brand(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.services.eligibility import campaign_facts_from

    camp = SimpleNamespace(
        id=uuid4(), brand_profile_id=BRAND, title="Festive gifting", brief=None,
        raw_brief=None, starts_on=None, ends_on=None,
    )  # fmt: skip
    req = SimpleNamespace(
        category="food", geographies=[], languages=[], platforms=[], content_types=[],
        max_rate_inr=None, min_followers=None, physical_attendance=False,
        attendance_city=None, preferred_categories=["lifestyle"],
    )  # fmt: skip
    product = SimpleNamespace(name="Craft lager 6-pack", category="beverages", description=None)
    brand = SimpleNamespace(industry="Food & beverages")
    facts = campaign_facts_from(camp, req, (), product, brand)
    assert facts.sensitive_tags == frozenset({"Alcohol"})
    assert facts.preferred_categories == ["lifestyle"]
    assert campaign_facts_from(camp, req).sensitive_tags == frozenset()
    # The brief is never read: brands write their restrictions there ("no alcohol").
    camp.brief = "Hard rules: no political or religious controversy; do not show with alcohol."
    camp.raw_brief = "No fairness or skin-whitening messaging. Try-on haul with honest sizing."
    assert campaign_facts_from(camp, req).sensitive_tags == frozenset()
