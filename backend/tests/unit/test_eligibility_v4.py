"""eligibility-v4 rules (pure functions, no database): each rule for each outcome it can give, the
pair status, and the worked examples of design Appendix A.

A.1 note: the design's R2 table was written for "verified account". By the decision of 25 Nov 2026
(synthetic data, OAuth ignored) the config says require_verified_account: false, so the example is
tested with "any account"; the original table is tested too, with the setting turned on.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.matching.config import RuleConfig, load_matching_config
from app.services import eligibility_v4 as v4
from app.services.eligibility_v4 import (
    Account,
    Block,
    Bundle,
    CampaignFacts,
    Competitor,
    CreatorFacts,
    Deal,
    Negotiation,
    Outcome,
    PairFacts,
    PairStatus,
    Post,
    Rate,
)

CONFIG = load_matching_config().eligibility
TODAY = date(2026, 11, 25)
BRAND, OTHER_BRAND = uuid4(), uuid4()


def cfg(key: str, **changes) -> RuleConfig:
    rule = CONFIG.rules[key]
    return RuleConfig(**{**rule.model_dump(), **changes}) if changes else rule


def creator(**kw) -> CreatorFacts:
    base = dict(
        creator_id=uuid4(), country_code="IN", city="Pune", languages=["en", "hi"],
        rates=[Rate("INSTAGRAM", "REEL", Decimal(8000)), Rate("INSTAGRAM", "STORY", Decimal(2000))],
        accounts=[Account("INSTAGRAM", 30_000)], preferred_models=["PAID"],
    )
    return CreatorFacts(**{**base, **kw})


def campaign(**kw) -> CampaignFacts:
    base = dict(campaign_id=uuid4(), brand_id=BRAND, brand_name="Aurum", title="Millet chips launch",
                today=TODAY)
    return CampaignFacts(**{**base, **kw})


def run(rule, key, k: CreatorFacts, c: CampaignFacts, **changes):
    return rule(PairFacts(k, c), cfg(key, **changes))


def outcome(rule, key, k, c, **changes) -> Outcome:
    return run(rule, key, k, c, **changes).outcome


# ---- R1 geography -------------------------------------------------------------------------


def info(result):
    return [e for e in result.evidence if e.kind == "INFO"]


def test_r1_geography_without_physical_presence_never_flags_a_place_in_the_country():
    r = lambda k, c: run(v4.rule_geography, "R1_GEOGRAPHY", k, c)  # noqa: E731
    assert r(creator(), campaign()).outcome == Outcome.SKIPPED
    for wanted in (["IN"], ["IN-MH"], ["Pune", "Mumbai"], ["IN-MH", "Mumbai"]):
        inside = r(creator(), campaign(geographies=wanted))
        assert inside.outcome == Outcome.PASS and not info(inside), wanted
    # another state: PASS, with an info note (information, not a flag)
    other_state = r(creator(city="Chennai"), campaign(geographies=["IN-MH"]))
    assert other_state.outcome == Outcome.PASS
    [note] = info(other_state)
    assert note.label == "Creator based outside the target area"
    assert "campaign wants IN-MH" in note.value_text
    # another city of a state named only by its cities: the same
    other_city = r(creator(), campaign(geographies=["Mumbai"]))
    assert other_city.outcome == Outcome.PASS and info(other_city)[0].label == note.label
    # a location we can't place: PASS with its own note
    for k in (creator(country_code=None, city=None), creator(city=None)):
        unknown = r(k, campaign(geographies=["IN-MH"]))
        assert unknown.outcome == Outcome.PASS
        assert info(unknown)[0].label == "Creator's location is not known"
    # another country is the only FAIL
    abroad = r(creator(country_code="AE", city="Dubai"), campaign(geographies=["IN-MH", "Pune"]))
    assert (abroad.outcome, abroad.reason) == (Outcome.FAIL, "Outside the campaign's countries")
    assert r(creator(country_code="AE", city="Dubai"), campaign(geographies=["IN"])
             ).outcome == Outcome.FAIL


def test_the_info_note_is_not_written_to_eligibility_exclusions():
    outside = creator(city="Chennai")
    run_ = v4.evaluate_all([outside], full_campaign(), CONFIG, "sha")
    result = run_.pairs[outside.creator_id]
    assert result.status == PairStatus.ELIGIBLE and result.flagged() == []
    assert v4.exclusion_rows(run_) == []
    geography = result.outcomes[0]
    assert geography.code == "GEOGRAPHY" and info(geography)


def test_r1_physical_presence_fails_a_creator_based_elsewhere():
    r = lambda k, c: run(v4.rule_geography, "R1_GEOGRAPHY", k, c)  # noqa: E731
    event = dict(physical_attendance=True, attendance_city="Mumbai")
    chennai = creator(city="Chennai")
    out = r(chennai, campaign(geographies=["IN-MH"], **event))
    assert out.outcome == Outcome.FAIL and "physical presence needed" in out.threshold_snapshot
    # another city of the same state, when only cities are named
    assert r(creator(), campaign(geographies=["Mumbai"], **event)).outcome == Outcome.FAIL
    assert r(creator(), campaign(geographies=["IN-MH", "Mumbai"], **event)).outcome == Outcome.PASS
    # willing to travel: a REVIEW, not a FAIL
    travels = r(creator(city="Chennai", travel_willingness=True),
                campaign(geographies=["IN-MH"], **event))
    assert (travels.outcome, travels.confidence) == (Outcome.REVIEW, 0.6)
    # a brand rule that asks for presence counts too (phrases from the config)
    for rule in ("must attend in person in Mumbai on 20 Oct 2026", "one store visit per week",
                 "local service area only"):
        local = campaign(geographies=["IN-MH"], mandatory_constraints=[rule])
        assert r(chennai, local).outcome == Outcome.FAIL, rule
    online = campaign(geographies=["IN-MH"], mandatory_constraints=["content must be original"])
    assert r(chennai, online).outcome == Outcome.PASS
    # unknown location is a REVIEW when presence is needed
    lost = r(creator(country_code=None, city=None), campaign(geographies=["IN-MH"], **event))
    assert (lost.outcome, lost.confidence) == (Outcome.REVIEW, 0.5)
    # another country fails either way
    assert r(creator(country_code="AE", city="Dubai", travel_willingness=True),
             campaign(geographies=["IN-MH"], **event)).outcome == Outcome.FAIL


# ---- R2 platform (Appendix A.1) -----------------------------------------------------------

INSTAGRAM = campaign(platforms=["INSTAGRAM"])
RATE = [Rate("INSTAGRAM", "REEL", Decimal(8000), id=uuid4())]


@pytest.mark.parametrize(("rates", "accounts", "expected", "reason"), [
    (RATE, [Account("INSTAGRAM", 30_000, verified=True)], Outcome.PASS, "Rate and account"),
    (RATE, [Account("INSTAGRAM", 30_000, verified=False)], Outcome.PASS, "Rate and account"),
    (RATE, [], Outcome.REVIEW, "No account to check reach"),
    ([], [Account("INSTAGRAM", 30_000, verified=True)], Outcome.REVIEW, "Price unknown"),
    ([], [Account("INSTAGRAM", 30_000, verified=False)], Outcome.REVIEW, "Price unknown"),
    ([], [], Outcome.FAIL, "Not on the platform"),
    ([Rate("YOUTUBE", "VIDEO", Decimal(9000))], [Account("YOUTUBE", 9_000)], Outcome.FAIL,
     "Not on the platform"),
])
def test_r2_a1_any_account_counts_and_oauth_never_changes_the_outcome(
        rates, accounts, expected, reason):
    """A.1 as decided on 25 Nov 2026: require_verified_account is false in the config."""
    assert CONFIG.rules["R2_PLATFORM"].settings["require_verified_account"] is False
    result = run(v4.rule_platform, "R2_PLATFORM", creator(rates=rates, accounts=accounts),
                 INSTAGRAM)
    assert result.outcome == expected and result.reason.startswith(reason)


def test_r2_verified_is_recorded_in_the_evidence_only():
    for verified, source in ((True, "oauth"), (False, "public")):
        account = Account("INSTAGRAM", 30_000, verified=verified, id=uuid4())
        result = run(v4.rule_platform, "R2_PLATFORM", creator(rates=RATE, accounts=[account]),
                     INSTAGRAM)
        proof = next(e for e in result.evidence if e.kind == "ACCOUNT")
        assert result.outcome == Outcome.PASS
        assert (proof.source, proof.source_table, proof.source_id) == (
            source, "social_accounts", account.id)
        assert proof.value_text == ("verified" if verified else "not verified")
    price = next(e for e in result.evidence if e.kind == "PRICE")
    assert (price.source_table, price.source_id) == ("rate_card_items", RATE[0].id)


@pytest.mark.parametrize(("rates", "accounts", "expected", "reason"), [
    (RATE, [Account("INSTAGRAM", 30_000, verified=True)], Outcome.PASS, "Rate and account"),
    (RATE, [Account("INSTAGRAM", 30_000, verified=False)], Outcome.REVIEW, "Numbers unverified"),
    (RATE, [], Outcome.REVIEW, "No account to check reach"),
    ([], [Account("INSTAGRAM", 30_000, verified=True)], Outcome.REVIEW, "Price unknown"),
    ([], [Account("INSTAGRAM", 30_000, verified=False)], Outcome.REVIEW,
     "Price unknown, numbers unverified"),
    ([], [], Outcome.FAIL, "Not on the platform"),
])
def test_r2_original_table_with_require_verified_account_on(rates, accounts, expected, reason):
    """The design's A.1 table as written: kept implemented behind the setting."""
    result = run(v4.rule_platform, "R2_PLATFORM", creator(rates=rates, accounts=accounts),
                 INSTAGRAM, require_verified_account=True)
    assert result.outcome == expected and result.reason.startswith(reason)


def test_r2_skipped_without_a_required_platform():
    assert outcome(v4.rule_platform, "R2_PLATFORM", creator(), campaign()) == Outcome.SKIPPED


# ---- R3 content type (Appendix A.2) --------------------------------------------------------

REEL_AND_STORIES = campaign(platforms=["INSTAGRAM"],
                            deliverables=[("INSTAGRAM_REEL", 1), ("INSTAGRAM_STORY", 2)])


def test_r3_a2_one_reel_and_two_stories():
    r = lambda k: run(v4.rule_content_type, "R3_CONTENT_TYPE", k, REEL_AND_STORIES)  # noqa: E731
    both = r(creator())
    assert both.outcome == Outcome.PASS and len(both.evidence) == 2
    reel_only = r(creator(rates=[Rate("INSTAGRAM", "REEL", Decimal(8000))]))
    assert reel_only.outcome == Outcome.REVIEW and "INSTAGRAM_STORY" in reel_only.reason
    youtube_only = r(creator(rates=[Rate("YOUTUBE", "VIDEO", Decimal(9000))]))
    assert youtube_only.outcome == Outcome.FAIL


def test_r3_the_main_deliverable_decides():
    r = lambda k, c: run(v4.rule_content_type, "R3_CONTENT_TYPE", k, c)  # noqa: E731
    assert r(creator(), campaign()).outcome == Outcome.SKIPPED
    assert r(creator(), campaign(content_types=["INSTAGRAM_REEL"])).outcome == Outcome.PASS
    # no counts: the first content type is the main one
    covered = r(creator(), campaign(content_types=["INSTAGRAM_REEL", "YOUTUBE_SHORT"]))
    assert covered.outcome == Outcome.PASS and covered.reason == "Offers the main deliverable"
    missing = next(e for e in covered.evidence if e.kind == "MISSING")
    assert missing.value_text == "missing: YOUTUBE_SHORT"
    assert "missing: YOUTUBE_SHORT" in covered.threshold_snapshot
    other = r(creator(), campaign(content_types=["YOUTUBE_SHORT", "INSTAGRAM_REEL"]))
    assert other.outcome == Outcome.REVIEW and "YOUTUBE_SHORT" in other.reason
    assert r(creator(), campaign(content_types=["YOUTUBE_SHORT"])).outcome == Outcome.FAIL
    # counts: the largest count is the main one, the first on a tie
    stories = campaign(deliverables=[("YOUTUBE_SHORT", 1), ("INSTAGRAM_STORY", 3)])
    assert v4.main_deliverable(stories) == "INSTAGRAM_STORY"
    assert r(creator(), stories).outcome == Outcome.PASS
    shorts = campaign(deliverables=[("YOUTUBE_SHORT", 3), ("INSTAGRAM_STORY", 1)])
    assert r(creator(), shorts).outcome == Outcome.REVIEW
    tie = campaign(deliverables=[("YOUTUBE_SHORT", 2), ("INSTAGRAM_STORY", 2)])
    assert v4.main_deliverable(tie) == "YOUTUBE_SHORT" and r(creator(), tie).outcome == Outcome.REVIEW
    # deliverables win over content_types
    both = campaign(content_types=["YOUTUBE_SHORT"], deliverables=[("INSTAGRAM_REEL", 2)])
    assert r(creator(), both).outcome == Outcome.PASS


# ---- R4 language ----------------------------------------------------------------------------


def test_r4_language_every_outcome():
    r = lambda k, c: run(v4.rule_language, "R4_LANGUAGE", k, c)  # noqa: E731
    assert r(creator(), campaign()).outcome == Outcome.SKIPPED
    assert r(creator(), campaign(languages=["hi", "mr"])).outcome == Outcome.PASS
    assert r(creator(), campaign(languages=["ta"])).outcome == Outcome.FAIL
    assert r(creator(languages=[]), campaign(languages=["hi"])).outcome == Outcome.REVIEW
    # Output03 shares count only while the content models are active
    rarely = creator(language_shares={"en": 0.95, "hi": 0.05})
    assert r(rarely, campaign(languages=["hi"])).outcome == Outcome.PASS
    active = campaign(languages=["hi"], content_models_active=True)
    few = r(rarely, active)
    assert few.outcome == Outcome.REVIEW and "5% of posts" in few.threshold_snapshot
    assert r(creator(language_shares={"hi": 0.4}), active).outcome == Outcome.PASS
    assert r(creator(language_shares=None), active).outcome == Outcome.PASS


# ---- R5 budget -------------------------------------------------------------------------------


def test_r5_budget_bands_follow_the_stretch_policy():
    r = lambda k, c: run(v4.rule_budget, "R5_BUDGET", k, c)  # noqa: E731
    reel = dict(content_types=["INSTAGRAM_REEL"])
    assert r(creator(), campaign(**reel)).outcome == Outcome.SKIPPED  # no budget set
    within = r(creator(), campaign(max_rate_inr=Decimal(10_000), **reel))
    assert within.outcome == Outcome.PASS and "ask ₹8,000" in within.threshold_snapshot
    above = r(creator(), campaign(max_rate_inr=Decimal(5_000), **reel))  # limit 15,000
    assert above.outcome == Outcome.REVIEW and "limit ₹15,000" in above.threshold_snapshot
    assert "₹3,000 (60.0%) over" in above.threshold_snapshot and 0 < above.confidence < 1
    over = r(creator(), campaign(max_rate_inr=Decimal(1_000), **reel))  # limit 5,000
    assert over.outcome == Outcome.FAIL
    assert above.evidence[0].source_table == "rate_card_items"


def test_r5_package_price_bundles_minimum_strict_and_unknown():
    r = lambda k, c: run(v4.rule_budget, "R5_BUDGET", k, c)  # noqa: E731
    package = dict(deliverables=[("INSTAGRAM_REEL", 1), ("INSTAGRAM_STORY", 2)])
    # 1 x 8,000 + 2 x 2,000 = 12,000
    exact = r(creator(), campaign(max_rate_inr=Decimal(12_000), **package))
    assert exact.outcome == Outcome.PASS and "ask ₹12,000" in exact.threshold_snapshot
    # a bundle that covers the whole package and is cheaper counts
    bundle = Bundle(((("INSTAGRAM", "REEL"), 1), (("INSTAGRAM", "STORY"), 2)), Decimal(9_000))
    cheaper = r(creator(bundles=[bundle]), campaign(max_rate_inr=Decimal(9_000), **package))
    assert cheaper.outcome == Outcome.PASS and "ask ₹9,000" in cheaper.threshold_snapshot
    # her own minimum is the ask when it is higher than the package
    minimum = r(creator(min_rate_inr=Decimal(20_000)),
                campaign(max_rate_inr=Decimal(12_000), **package))
    assert minimum.outcome == Outcome.REVIEW and "ask ₹20,000" in minimum.threshold_snapshot
    # strict budget: no stretch, the limit is the budget
    strict = r(creator(), campaign(max_rate_inr=Decimal(11_000), strict_budget=True, **package))
    assert strict.outcome == Outcome.FAIL and "strict, no stretch" in strict.threshold_snapshot
    loose = r(creator(), campaign(max_rate_inr=Decimal(11_000), **package))
    assert loose.outcome == Outcome.REVIEW
    # one deliverable without a rate: the price is unknown, never "affordable"
    unknown = r(creator(rates=[Rate("INSTAGRAM", "REEL", Decimal(100))]),
                campaign(max_rate_inr=Decimal(50_000), **package))
    assert (unknown.outcome, unknown.reason) == (Outcome.REVIEW, "Price unknown")
    # a budget that is not a positive amount is skipped, not treated as zero
    assert r(creator(), campaign(max_rate_inr=Decimal(0), **package)).outcome == Outcome.SKIPPED


# ---- R6 creator block ------------------------------------------------------------------------


def test_r6_creator_block_compares_taxonomy_ids():
    r = lambda k, c: run(v4.rule_creator_block, "R6_CREATOR_BLOCK", k, c)  # noqa: E731
    food = campaign(category="food_and_cooking")
    assert r(creator(), food).outcome == Outcome.PASS
    assert r(creator(is_paused=True), food).outcome == Outcome.FAIL
    assert r(creator(excluded_brand_ids=[str(BRAND)]), food).outcome == Outcome.FAIL
    # an older word and an id name the same category
    assert r(creator(excluded_categories=["food"]), food).outcome == Outcome.FAIL
    assert r(creator(excluded_categories=["food_and_cooking"]), campaign(category="food")
             ).outcome == Outcome.FAIL
    # the product's category counts too
    by_product = campaign(category="lifestyle_and_daily_life", product_category="food")
    assert r(creator(excluded_categories=["food_and_cooking"]), by_product).outcome == Outcome.FAIL
    # another category, and a blocked word that is not in the taxonomy, match nothing
    assert r(creator(excluded_categories=["travel", "Alcohol", "Gambling"]), food
             ).outcome == Outcome.PASS
    # a blocked subcategory does not block its sibling
    yoga = "health_and_wellness__yoga_and_meditation"
    fitness = campaign(category="health_and_wellness__fitness_and_workouts")
    assert r(creator(excluded_categories=[yoga]), fitness).outcome == Outcome.PASS
    assert r(creator(excluded_categories=[yoga]), campaign(category=yoga)).outcome == Outcome.FAIL
    assert r(creator(excluded_categories=["health_and_wellness"]), fitness).outcome == Outcome.FAIL


def test_r6_blocked_words_outside_the_taxonomy_are_a_review_never_a_fail():
    r = lambda k, c: run(v4.rule_creator_block, "R6_CREATOR_BLOCK", k, c)  # noqa: E731
    blocks = creator(excluded_categories=["Alcohol", "Gambling", "Crypto"])
    plain = campaign(category="food_and_cooking", brief="Launching our millet chips in Pune.")
    assert r(blocks, plain).outcome == Outcome.PASS
    for field, text, phrase, place in (
        ("brand_industry", "Alcoholic beverages", "alcoholic", "the brand's industry"),
        ("brand_vertical", "crypto", "crypto", "the brand's vertical"),
        ("product_name", "Royal Oak Whisky 750 ml", "whisky", "the product name"),
        ("product_category", "online_casino", "casino", "the product category"),
        ("brief", "Promote our new CRAFT BEER range this Diwali.", "beer", "the brief"),
    ):
        found = r(blocks, campaign(category="food_and_cooking", **{field: text}))
        assert found.outcome == Outcome.REVIEW, field
        assert f"“{phrase}” found in {place}" in found.threshold_snapshot
        assert "the creator blocks" in found.threshold_snapshot
        assert found.reason.endswith(" campaigns") and "campaigns campaigns" not in found.reason
        assert found.confidence == 0.6 and found.evidence[0].source_table == "creator_preferences"
    # whole words only: "beers" in "Beersheba", "rum" in "drum", "gin" in "ginger" do not match
    text = "Shot in Beersheba with a drum kit and ginger tea"
    assert r(blocks, campaign(brief=text)).outcome == Outcome.PASS
    # only the creator's own blocked words are looked up
    assert r(creator(excluded_categories=["Tobacco"]), campaign(brief="craft beer")
             ).outcome == Outcome.PASS
    # a word that is not in the list matches nothing; a taxonomy block still FAILs first
    assert r(creator(excluded_categories=["Astrology"]), campaign(brief="astrology app")
             ).outcome == Outcome.PASS
    both = creator(excluded_categories=["Alcohol", "food"])
    assert r(both, campaign(category="food_and_cooking", brief="beer")).outcome == Outcome.FAIL
    words = CONFIG.rules["R6_CREATOR_BLOCK"].settings["blocked_keywords"]
    assert {"alcohol", "tobacco", "gambling", "betting apps", "crypto"} <= set(words)


def test_r6_reason_never_says_campaigns_twice():
    """A blocked label that already ends in "campaigns" is not given a second one."""
    assert v4._campaigns("Political campaigns") == "Political campaigns"
    assert v4._campaigns("Alcohol") == "Alcohol campaigns"

def test_no_rule_reads_raw_category_strings(monkeypatch):
    """R6 and R12 go through the taxonomy normaliser: with it switched off, a category that is
    written identically on both sides no longer matches."""
    k = creator(excluded_categories=["food_and_cooking"])
    c = campaign(category="food_and_cooking")
    assert outcome(v4.rule_creator_block, "R6_CREATOR_BLOCK", k, c) == Outcome.FAIL
    monkeypatch.setattr(v4, "normalise_category", lambda value: None)
    assert outcome(v4.rule_creator_block, "R6_CREATOR_BLOCK", k, c) == Outcome.PASS


# ---- R7 availability -------------------------------------------------------------------------


def test_r7_availability_every_outcome():
    r = lambda k, c: run(v4.rule_availability, "R7_AVAILABILITY", k, c)  # noqa: E731
    april = campaign(starts_on=date(2027, 4, 1), ends_on=date(2027, 4, 10))  # 10 days
    block = lambda a, b, status: Block(date(2027, 4, a), date(2027, 4, b), status, uuid4())  # noqa: E731
    assert r(creator(), campaign()).outcome == Outcome.SKIPPED
    assert r(creator(), april).outcome == Outcome.PASS
    # AWAY (unreachable) on every day: the only FAIL, as one block or several together
    away = creator(availability=[Block(date(2027, 3, 20), date(2027, 4, 20), "AWAY", uuid4())])
    assert r(away, april).outcome == Outcome.FAIL
    assert r(creator(availability=[block(1, 5, "AWAY"), block(6, 10, "AWAY")]), april
             ).outcome == Outcome.FAIL
    # BUSY (booked) on every day is a REVIEW; so is a full cover that needs BUSY days
    busy = r(creator(availability=[Block(date(2027, 3, 20), date(2027, 4, 20), "BUSY", uuid4())]),
             april)
    assert (busy.outcome, busy.reason) == (Outcome.REVIEW, "Booked or away for the whole campaign")
    mixed = r(creator(availability=[block(1, 5, "AWAY"), block(6, 10, "BUSY")]), april)
    assert mixed.outcome == Outcome.REVIEW and "5 of them away" in mixed.threshold_snapshot
    # 4 of 10 days: a PASS, with the overlap in the evidence and the snapshot
    small = r(creator(availability=[block(2, 5, "AWAY")]), april)
    assert small.outcome == Outcome.PASS and "blocked 4 of 10 days (40%)" in small.threshold_snapshot
    assert small.evidence[0].source_table == "creator_availability"
    # 5 of 10 days is the threshold (review_min_overlap_share: 0.5), BUSY and AWAY together
    half = r(creator(availability=[block(2, 4, "BUSY"), block(8, 9, "AWAY")]), april)
    assert (half.outcome, half.confidence) == (Outcome.REVIEW, 0.5)
    assert r(creator(availability=[block(2, 4, "BUSY"), block(3, 6, "BUSY")]), april
             ).outcome == Outcome.REVIEW
    free = creator(availability=[Block(date(2027, 3, 1), date(2027, 5, 1), "AVAILABLE")])
    assert r(free, april).outcome == Outcome.PASS
    outside = creator(availability=[Block(date(2027, 5, 1), date(2027, 5, 9), "AWAY")])
    assert r(outside, april).outcome == Outcome.PASS
    settings = CONFIG.rules["R7_AVAILABILITY"].settings
    assert settings["review_min_overlap_share"] == 0.5
    assert settings["full_cover_fail_statuses"] == ["AWAY", "UNAVAILABLE"]
    lower = run(v4.rule_availability, "R7_AVAILABILITY",
                creator(availability=[block(2, 5, "BUSY")]), april, review_min_overlap_share=0.4)
    assert lower.outcome == Outcome.REVIEW


def test_r7_unavailable_counts_as_unreachable_like_away():
    r = lambda k, c: run(v4.rule_availability, "R7_AVAILABILITY", k, c)  # noqa: E731
    april = campaign(starts_on=date(2027, 4, 1), ends_on=date(2027, 4, 10))
    block = lambda a, b, status: Block(date(2027, 4, a), date(2027, 4, b), status, uuid4())  # noqa: E731
    assert r(creator(availability=[block(1, 10, "UNAVAILABLE")]), april).outcome == Outcome.FAIL
    # AWAY and UNAVAILABLE days together cover the window
    both = r(creator(availability=[block(1, 4, "AWAY"), block(5, 10, "unavailable")]), april)
    assert both.outcome == Outcome.FAIL and "10 of them away" in both.threshold_snapshot
    # BUSY stays "booked": a full cover that needs BUSY days is a REVIEW
    assert r(creator(availability=[block(1, 4, "UNAVAILABLE"), block(5, 10, "BUSY")]), april
             ).outcome == Outcome.REVIEW
    assert r(creator(availability=[block(1, 4, "UNAVAILABLE")]), april).outcome == Outcome.PASS


def test_r7_in_person_attendance_and_an_unknown_city():
    r = lambda k, c: run(v4.rule_availability, "R7_AVAILABILITY", k, c)  # noqa: E731
    event = campaign(physical_attendance=True, attendance_city="Mumbai")
    assert r(creator(), event).outcome == Outcome.FAIL  # in Pune, does not travel
    assert r(creator(travel_willingness=True), event).outcome == Outcome.PASS
    assert r(creator(city="Mumbai"), event).outcome == Outcome.PASS
    unknown = r(creator(city=None), event)
    assert (unknown.outcome, unknown.reason) == (Outcome.REVIEW, "City unknown")
    assert r(creator(city=None, travel_willingness=True), event).outcome == Outcome.PASS
    # an unknown city does not hide a fully blocked window
    dated = campaign(physical_attendance=True, attendance_city="Mumbai",
                     starts_on=date(2027, 4, 1), ends_on=date(2027, 4, 10))
    blocked = creator(city=None, availability=[Block(date(2027, 3, 1), date(2027, 5, 1), "AWAY")])
    assert r(blocked, dated).outcome == Outcome.FAIL


# ---- R8 followers ----------------------------------------------------------------------------


def test_r8_followers_keeps_follower_floor_v1():
    r = lambda k, c: run(v4.rule_followers, "R8_FOLLOWERS", k, c)  # noqa: E731
    wants = campaign(platforms=["INSTAGRAM"], min_followers=25_000)  # floor 12,900
    assert r(creator(), campaign()).outcome == Outcome.SKIPPED
    assert r(creator(), wants).outcome == Outcome.PASS
    between = r(creator(accounts=[Account("INSTAGRAM", 13_000, snapshot_id=uuid4())]), wants)
    assert between.outcome == Outcome.REVIEW and "floor 12,900" in between.threshold_snapshot
    assert between.evidence[0].source_table == "social_metric_snapshots"
    assert r(creator(accounts=[Account("INSTAGRAM", 12_800)]), wants).outcome == Outcome.FAIL
    unknown = r(creator(accounts=[Account("INSTAGRAM", None)]), wants)
    assert (unknown.outcome, unknown.reason) == (Outcome.REVIEW, "Follower count unknown")
    # only the campaign's platforms count, and the largest account wins
    elsewhere = creator(accounts=[Account("YOUTUBE", 900_000), Account("INSTAGRAM", 100)])
    assert r(elsewhere, wants).outcome == Outcome.FAIL
    two = creator(accounts=[Account("INSTAGRAM", 100), Account("INSTAGRAM", 26_000)])
    assert r(two, wants).outcome == Outcome.PASS


# ---- R9 competitor (Appendix A.4) -----------------------------------------------------------

CONFIRMED = datetime(2026, 11, 1, tzinfo=UTC)
SATTVA = Competitor("Sattva", frozenset({"sattva", "sattvafoods"}), "PAID_ONLY", 180, "EXCLUDE")
AURUM_VS_SATTVA = campaign(competitors=[SATTVA], confirmed_at=CONFIRMED)


def post(days_ago: int, association="SPONSORED", confidence=0.95, **kw) -> Post:
    return Post(CONFIRMED - timedelta(days=days_ago), kw.pop("brand_entity", "Sattva"),
                association=association, confidence=confidence, id=uuid4(), **kw)


def test_r9_a4_priya_meera_arjun_kabir():
    r = lambda k, c=AURUM_VS_SATTVA: run(v4.rule_competitor, "R9_COMPETITOR", k, c)  # noqa: E731
    priya = r(creator(posts=[post(67)]))
    assert priya.outcome == Outcome.FAIL
    assert priya.evidence[0].source_table == "creator_content_items"
    meera = r(creator(posts=[post(30, "ORGANIC")]))
    assert meera.outcome == Outcome.PASS  # PAID_ONLY needs a sponsored post
    arjun = r(creator(posts=[post(200)]))
    assert arjun.outcome == Outcome.PASS  # outside the 180 days
    kabir = r(creator(posts=[post(30, confidence=0.4)]))
    assert kabir.outcome == Outcome.REVIEW and "not verified" in kabir.reason
    assert r(creator(), campaign()).outcome == Outcome.SKIPPED


def test_r9_handles_flags_actions_and_the_lookback_anchor():
    r = lambda k, c: run(v4.rule_competitor, "R9_COMPETITOR", k, c)  # noqa: E731
    # a caption @handle matches without a resolved brand_entity
    handle = creator(posts=[post(10, brand_entity=None, caption="Loving my @Sattva_Foods box")])
    assert r(handle, AURUM_VS_SATTVA).outcome == Outcome.FAIL
    # the platform's paid tag decides when it exists, whatever the confidence
    assert r(creator(posts=[post(10, confidence=0.2, paid_flag=True)]), AURUM_VS_SATTVA
             ).outcome == Outcome.FAIL
    assert r(creator(posts=[post(10, confidence=0.99, paid_flag=False)]), AURUM_VS_SATTVA
             ).outcome == Outcome.REVIEW
    # action FLAG never fails, even for a verified paid post
    flag = campaign(competitors=[replace(SATTVA, action="FLAG")], confirmed_at=CONFIRMED)
    assert r(creator(posts=[post(10)]), flag).outcome == Outcome.REVIEW
    # ANY_MENTION: an organic mention is a REVIEW
    mention = campaign(competitors=[replace(SATTVA, association="ANY_MENTION")],
                       confirmed_at=CONFIRMED)
    assert r(creator(posts=[post(10, "ORGANIC")]), mention).outcome == Outcome.REVIEW
    # the window is counted from the confirmation date, not from today
    late = campaign(competitors=[SATTVA], confirmed_at=CONFIRMED + timedelta(days=150))
    assert r(creator(posts=[post(67)]), late).outcome == Outcome.PASS  # 217 days before
    assert r(creator(posts=[post(1, brand_entity="Other brand")]), AURUM_VS_SATTVA
             ).outcome == Outcome.PASS


# ---- R10 deal model --------------------------------------------------------------------------


def test_r10_deal_model_every_outcome_and_never_fails():
    r = lambda k, c: outcome(v4.rule_deal_model, "R10_DEAL_MODEL", k, c)  # noqa: E731
    assert r(creator(), campaign()) == Outcome.SKIPPED
    assert r(creator(preferred_models=[]), campaign(collaboration_model="BARTER")) == Outcome.SKIPPED
    assert r(creator(), campaign(collaboration_model="PAID")) == Outcome.PASS
    assert r(creator(), campaign(collaboration_model="BARTER")) == Outcome.REVIEW
    assert CONFIG.rules["R10_DEAL_MODEL"].mode == "soft"


# ---- R11 content rules -----------------------------------------------------------------------


def test_r11_content_rules_name_both_phrases():
    r = lambda k, c: run(v4.rule_content_rules, "R11_CONTENT_RULES", k, c)  # noqa: E731
    hers = ["script approval stays with the creator", "vegetarian products only",
            "no before/after weight-loss claims"]
    assert r(creator(content_restrictions=hers), campaign()).outcome == Outcome.SKIPPED
    rules = campaign(mandatory_constraints=["script approved by the brand before posting"])
    assert r(creator(), rules).outcome == Outcome.PASS  # the creator stated none
    clash = r(creator(content_restrictions=hers), rules)
    assert clash.outcome == Outcome.REVIEW
    assert "script approved by the brand" in clash.threshold_snapshot
    assert "script approval stays with the creator" in clash.threshold_snapshot
    meat = campaign(mandatory_constraints=["must cook chicken on camera"])
    assert r(creator(content_restrictions=hers), meat).outcome == Outcome.REVIEW
    # a prohibition is not a demand: "no before/after ..." agrees with her restriction
    agree = campaign(mandatory_constraints=["no before/after transformation claims",
                                            "vegetarian only", "content must be original"])
    assert r(creator(content_restrictions=hers), agree).outcome == Outcome.PASS
    demand = campaign(mandatory_constraints=["must show before and after results"])
    assert r(creator(content_restrictions=hers), demand).outcome == Outcome.REVIEW


# ---- R12 exclusivity (Appendix A.5) ----------------------------------------------------------

SATTVA_DEAL = Deal(OTHER_BRAND, "COMPLETED", date(2027, 2, 1), date(2027, 3, 10),
                   category="food_and_cooking", exclusivity_days=30,
                   exclusivity_scope="millet snacks", brand_name="Sattva", id=uuid4(),
                   campaign_id=uuid4())


def aurum(start: date, end: date, **kw) -> CampaignFacts:
    return campaign(category="food_and_cooking", product_name="Ragi millet chips",
                    starts_on=start, ends_on=end, **kw)


def test_r12_a5_sattva_then_aurum():
    r = lambda k, c: run(v4.rule_exclusivity, "R12_EXCLUSIVITY", k, c)  # noqa: E731
    priya = creator(deals=[SATTVA_DEAL])
    signed = r(priya, aurum(date(2027, 4, 1), date(2027, 4, 15)))
    assert signed.outcome == Outcome.FAIL
    assert "locked until 2027-04-09" in signed.threshold_snapshot  # 10 Mar + 30 days
    assert signed.evidence[0].source_table == "collaborations"
    assert r(priya, aurum(date(2027, 4, 12), date(2027, 4, 26))).outcome == Outcome.PASS
    proposal = Negotiation(OTHER_BRAND, uuid4(), date(2027, 2, 1), date(2027, 3, 10),
                           "food_and_cooking", 30, "millet snacks", "Sattva", uuid4())
    talking = r(creator(negotiations=[proposal]), aurum(date(2027, 4, 1), date(2027, 4, 15)))
    assert talking.outcome == Outcome.REVIEW and talking.evidence[0].source_table == "proposals"


def test_r12_scope_status_and_own_brand():
    r = lambda k, c: outcome(v4.rule_exclusivity, "R12_EXCLUSIVITY", k, c)  # noqa: E731
    april = (date(2027, 4, 1), date(2027, 4, 15))
    assert r(creator(), aurum(*april)) == Outcome.PASS  # no earlier deal
    # another category: the lock does not cover this campaign
    travel = campaign(category="travel", starts_on=april[0], ends_on=april[1])
    assert r(creator(deals=[SATTVA_DEAL]), travel) == Outcome.PASS
    # a cancelled deal locks nothing; a deal without exclusivity days locks nothing
    assert r(creator(deals=[replace(SATTVA_DEAL, status="CANCELLED")]), aurum(*april)) == Outcome.PASS
    assert r(creator(deals=[replace(SATTVA_DEAL, exclusivity_days=0)]), aurum(*april)) == Outcome.PASS
    # her earlier deal with the same brand is not a clash
    assert r(creator(deals=[replace(SATTVA_DEAL, brand_id=BRAND)]), aurum(*april)) == Outcome.PASS
    # no scope written: the earlier campaign's category is the scope
    assert r(creator(deals=[replace(SATTVA_DEAL, exclusivity_scope=None)]), aurum(*april)
             ) == Outcome.FAIL
    # the scope's own words, when it is not a category
    worded = replace(SATTVA_DEAL, exclusivity_scope="ragi chips", category=None)
    assert r(creator(deals=[worded]), aurum(*april)) == Outcome.FAIL
    # a brand this campaign lists as a competitor
    rival = replace(SATTVA_DEAL, exclusivity_scope="protein bars", category="travel")
    listed = aurum(*april, competitors=[SATTVA])
    assert r(creator(deals=[rival]), aurum(*april)) == Outcome.PASS
    assert r(creator(deals=[rival]), listed) == Outcome.FAIL
    # an open-ended signed deal is locked until it ends
    open_ended = replace(SATTVA_DEAL, status="ACTIVE", ends_on=None)
    assert r(creator(deals=[open_ended]), aurum(date(2028, 1, 1), date(2028, 1, 9))) == Outcome.FAIL


# ---- R13 workload ----------------------------------------------------------------------------


def test_r13_workload_every_outcome_and_never_fails():
    r = lambda k, c: run(v4.rule_workload, "R13_WORKLOAD", k, c)  # noqa: E731
    april = campaign(starts_on=date(2027, 4, 5), ends_on=date(2027, 4, 20))
    in_april = Deal(OTHER_BRAND, "ACTIVE", date(2027, 3, 20), date(2027, 4, 3))
    in_may = Deal(OTHER_BRAND, "ACTIVE", date(2027, 5, 1), date(2027, 5, 9))
    cancelled = Deal(OTHER_BRAND, "CANCELLED", date(2027, 4, 1), date(2027, 4, 9))
    assert r(creator(), april).outcome == Outcome.SKIPPED  # the creator set no limit
    busy = creator(max_campaigns_month=2, deals=[in_april, in_april, in_may, cancelled])
    full = r(busy, april)
    assert full.outcome == Outcome.REVIEW and "2 collaboration(s) in Apr 2027" in full.threshold_snapshot
    assert r(creator(max_campaigns_month=3, deals=[in_april, in_april, in_may]), april
             ).outcome == Outcome.PASS
    assert CONFIG.rules["R13_WORKLOAD"].mode == "soft"


# ---- evaluation: all rules run, status from all outcomes ------------------------------------


def full_campaign(**kw) -> CampaignFacts:
    base = dict(
        category="food_and_cooking", geographies=["IN-MH"], languages=["hi"],
        platforms=["INSTAGRAM"], content_types=["INSTAGRAM_REEL"], max_rate_inr=Decimal(10_000),
        min_followers=20_000, collaboration_model="PAID",
        starts_on=date(2027, 4, 1), ends_on=date(2027, 4, 15),
    )
    return campaign(**{**base, **kw})


def test_an_eligible_pair_runs_all_thirteen_rules_in_order():
    result = v4.evaluate(PairFacts(creator(), full_campaign()), CONFIG)
    assert result.status == PairStatus.ELIGIBLE
    assert [o.code for o in result.outcomes] == [
        "GEOGRAPHY", "PLATFORM", "CONTENT_TYPE", "LANGUAGE", "BUDGET", "CREATOR_BLOCK",
        "AVAILABILITY", "FOLLOWERS", "COMPETITOR", "DEAL_MODEL", "CONTENT_RULES", "EXCLUSIVITY",
        "WORKLOAD"]
    groups = result.by_outcome()
    assert groups["FAIL"] == [] and groups["REVIEW"] == []
    assert groups["SKIPPED"] == ["COMPETITOR", "CONTENT_RULES", "WORKLOAD"]
    assert "AUDIENCE" not in {o.code for o in result.outcomes}  # no audience rule
    assert all(len(o.threshold_snapshot) <= 240 and len(o.detail) <= 240 for o in result.outcomes)


def test_every_rule_still_runs_after_a_fail_and_every_reason_is_kept():
    far = creator(country_code="AE", city="Dubai", languages=["ta"],
                  accounts=[Account("INSTAGRAM", 100)],
                  rates=[Rate("INSTAGRAM", "REEL", Decimal(90_000))], preferred_models=["BARTER"])
    result = v4.evaluate(PairFacts(far, full_campaign()), CONFIG)
    assert result.status == PairStatus.EXCLUDED and len(result.outcomes) == 13
    groups = result.by_outcome()
    assert groups["FAIL"] == ["GEOGRAPHY", "LANGUAGE", "BUDGET", "FOLLOWERS"]
    assert groups["REVIEW"] == ["DEAL_MODEL"]  # a soft rule after four hard FAILs
    assert [o.code for o in result.flagged()] == [
        "GEOGRAPHY", "LANGUAGE", "BUDGET", "FOLLOWERS", "DEAL_MODEL"]


def test_status_is_review_when_nothing_fails_and_review_pairs_stay_scorable():
    barter = creator(preferred_models=["BARTER"])
    eligible, excluded = creator(), creator(country_code="AE", city="Dubai")
    run_ = v4.evaluate_all([barter, eligible, excluded], full_campaign(), CONFIG, "sha")
    assert run_.status_of(barter.creator_id) == PairStatus.REVIEW
    assert run_.status_counts() == {"ELIGIBLE": 1, "REVIEW": 1, "EXCLUDED": 1}
    assert run_.scorable == {barter.creator_id, eligible.creator_id}  # only FAIL removes a creator
    assert (run_.rule_version, run_.config_sha256) == ("eligibility-v4", "sha")
    table = run_.counts()
    assert table["GEOGRAPHY"] == {"PASS": 2, "REVIEW": 0, "FAIL": 1, "SKIPPED": 0}
    assert table["DEAL_MODEL"]["REVIEW"] == 1
    assert v4.STORED_STATUS[PairStatus.REVIEW].value == "REVIEW_REQUIRED"


def test_a_soft_rule_can_never_exclude():
    def failing(pair, cfg):
        return v4.RuleOutcome(cfg.code, Outcome.FAIL, "made up")

    rules = tuple((key, failing if key == "R10_DEAL_MODEL" else fn) for key, fn in v4.RULES)
    original, v4.RULES = v4.RULES, rules
    try:
        result = v4.evaluate(PairFacts(creator(), full_campaign()), CONFIG)
    finally:
        v4.RULES = original
    assert result.status == PairStatus.REVIEW
    assert result.by_outcome()["REVIEW"] == ["DEAL_MODEL"]


def test_exclusion_rows_are_written_for_fail_and_review_with_outcome():
    barter = creator(preferred_models=["BARTER"], country_code="AE", city="Dubai")
    run_ = v4.evaluate_all([barter, creator()], full_campaign(), CONFIG, "sha")
    rows = v4.exclusion_rows(run_)
    assert sorted((r.rule_code, r.outcome) for r in rows) == [
        ("DEAL_MODEL", "REVIEW"), ("GEOGRAPHY", "FAIL")]
    assert all(r.rule_version == "eligibility-v4" and r.creator_id == barter.creator_id
               for r in rows)
    geo = next(r for r in rows if r.rule_code == "GEOGRAPHY")
    assert "campaign wants IN-MH" in geo.detail and len(geo.detail) <= 240
    assert geo.confidence == Decimal("1.0")


def test_r3_carousel_and_youtube_live_use_the_rate_card_rows_that_price_them():
    # B06 keeps a live stream as content type OTHER and a carousel as CAROUSEL.
    from app.core.content_types import rate_card_key

    assert rate_card_key("YOUTUBE_LIVE") == ("YOUTUBE", "OTHER")
    assert rate_card_key("INSTAGRAM_CAROUSEL") == ("INSTAGRAM", "CAROUSEL")
    assert rate_card_key("YOUTUBE_VIDEO") == ("YOUTUBE", "VIDEO")
    wanted = campaign(platforms=["INSTAGRAM", "YOUTUBE"],
                      deliverables=[("INSTAGRAM_CAROUSEL", 2), ("YOUTUBE_LIVE", 1)])
    rates = [Rate("INSTAGRAM", "CAROUSEL", Decimal(5000)), Rate("YOUTUBE", "OTHER", Decimal(15000))]
    both = run(v4.rule_content_type, "R3_CONTENT_TYPE", creator(rates=rates), wanted)
    assert both.outcome == Outcome.PASS and len(both.evidence) == 2
    # The carousel (2) is the main deliverable: without its rate, a live-only creator is a REVIEW.
    live_only = run(v4.rule_content_type, "R3_CONTENT_TYPE", creator(rates=rates[1:]), wanted)
    assert live_only.outcome == Outcome.REVIEW and "INSTAGRAM_CAROUSEL" in live_only.reason
    no_live = run(v4.rule_content_type, "R3_CONTENT_TYPE", creator(rates=rates[:1]), wanted)
    assert no_live.outcome == Outcome.PASS and "missing: YOUTUBE_LIVE" in no_live.threshold_snapshot


# ---- price of the package: what the creator's own rate card says ---------------------------

ANISHKA_RATES = [Rate("INSTAGRAM", "REEL", Decimal(16500)), Rate("INSTAGRAM", "STORY", Decimal(4300)),
                 Rate("INSTAGRAM", "POST", Decimal(8000)), Rate("YOUTUBE", "VIDEO", Decimal(15500))]


def test_unconfirmed_campaign_prices_one_of_each_type_not_the_cheapest_line():
    """Anishka: a campaign asking for a Reel and a Story without confirmed counts was priced at
    4,300 (her Story alone); her card says 16,500 + 4,300 = 20,800."""
    k = creator(rates=ANISHKA_RATES)
    c = campaign(platforms=["INSTAGRAM"], content_types=["INSTAGRAM_REEL", "INSTAGRAM_STORY"],
                 max_rate_inr=Decimal(5000))
    price, used = v4.package_for(k, c)
    assert price == Decimal(20800) and {(r.content_type, r.amount) for r in used} == {
        ("REEL", Decimal(16500)), ("STORY", Decimal(4300))}
    check, _ = v4.price_check(k, c)
    assert check.ask == Decimal(20800)


def test_confirmed_counts_price_each_line_and_a_covering_bundle_may_be_cheaper():
    k = creator(rates=ANISHKA_RATES)
    c = campaign(content_types=["INSTAGRAM_REEL", "INSTAGRAM_STORY"],
                 deliverables=[("INSTAGRAM_REEL", 1), ("INSTAGRAM_STORY", 2)])
    assert v4.package_for(k, c)[0] == Decimal(25100)  # 16,500 + 2 x 4,300
    bundle = Bundle(((("INSTAGRAM", "REEL"), 1), (("INSTAGRAM", "STORY"), 2)), Decimal(22000))
    assert v4.package_for(replace(k, bundles=[bundle]), c)[0] == Decimal(22000)
    no_story = creator(rates=ANISHKA_RATES[:1])
    assert v4.package_for(no_story, c)[0] is None  # never a partial sum


def test_without_content_types_the_cheapest_rate_on_the_platform_is_kept():
    k = creator(rates=ANISHKA_RATES)
    assert v4.package_for(k, campaign(platforms=["YOUTUBE"]))[0] == Decimal(15500)


def test_card_price_matches_the_rate_card_by_platform_and_format():
    from types import SimpleNamespace as Row

    from app.services.card_price import card_price

    rows = [Row(platform="INSTAGRAM", content_type="REEL", rate_amount=Decimal(16500)),
            Row(platform="INSTAGRAM", content_type="STORY", rate_amount=Decimal(4300)),
            Row(platform="BLUESKY", content_type="POST", rate_amount=Decimal(900)),
            Row(platform="INSTAGRAM", content_type="POST", rate_amount=Decimal(8000)),
            Row(platform="INSTAGRAM", content_type="REEL", rate_amount=Decimal(9000), currency="USD"),
            Row(platform="INSTAGRAM", content_type="REEL", rate_amount=Decimal(1000),
                effective_from=date(2099, 1, 1))]
    out = card_price([("INSTAGRAM_REEL", 1), ("INSTAGRAM_STORY", 1)], rows, today=TODAY)
    assert (out.units, out.total) == ([16500.0, 4300.0], 20800.0)
    # An Instagram post is priced at her Instagram rate, never her (cheaper) Bluesky one.
    assert card_price([("INSTAGRAM_POST", 2)], rows, today=TODAY).total == 16000.0
    missing = card_price([("INSTAGRAM_REEL", 1), ("YOUTUBE_VIDEO", 1)], rows, today=TODAY)
    assert (missing.units, missing.total) == ([16500.0, None], None)
    bundle = Row(items=[{"rate_key": "INSTAGRAM_REEL", "quantity": 1},
                        {"rate_key": "INSTAGRAM_STORY", "quantity": 1}], price_inr=Decimal(19000))
    assert card_price([("INSTAGRAM_REEL", 1), ("INSTAGRAM_STORY", 1)], rows, [bundle],
                      today=TODAY).total == 19000.0
