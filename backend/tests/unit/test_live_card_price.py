"""Her price, the same on every screen (decisions of 1 Dec 2026).

- The card (card_price): itemised lines, a cheaper covering bundle and her minimum as lines of
  their own, so a table of lines always adds up to the total; a bundle may name its rows by B06's
  format (YOUTUBE_LONG_FORM) or by the deliverable (YOUTUBE_VIDEO).
- No cap: the ask is still her price (NO_BUDGET has no band, but an ask).
- Stored match rows: E01 / E02 / E04 / B11 / B12 / the shortlist check read the ask and its band
  from today's rate card (live_price), never the row's old value, and write nothing.
- B12 / E02 terms carry the server's card total and the bundle line, never a client-side sum.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace as Row

from sqlalchemy import select

from app.core.content_types import bundle_item_key
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_preference import CreatorPreference
from app.models.enums import Platform, UserRole
from app.models.match_score import MatchScore
from app.models.rate_card_bundle import RateCardBundle
from app.models.rate_card_item import RateCardItem
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND
from app.services.budget_policy import PriceBand, classify_price
from app.services.card_price import card_price
from app.services.discovery import DiscoveryService
from tests.unit import test_discovery as disc

db = disc.db
TODAY = date(2026, 12, 1)


def rate(platform: str, content_type: str, amount: int) -> Row:
    return Row(platform=platform, content_type=content_type, rate_amount=Decimal(amount))


# ---- the card ------------------------------------------------------------------------------


def test_a_cheaper_bundle_is_a_line_of_its_own_and_the_table_adds_up():
    """Harish x Taj: Reel 67,000 + Story 25,000 + Video 122,000 = 2,14,000; his "YouTube +
    Instagram combo" covers it for 2,02,000."""
    rates = [rate("INSTAGRAM", "REEL", 67000), rate("INSTAGRAM", "STORY", 25000),
             rate("YOUTUBE", "VIDEO", 122000)]
    combo = Row(name="YouTube + Instagram combo", price_inr=Decimal(202000),
                items=[{"rate_key": "YOUTUBE_VIDEO", "quantity": 1},
                       {"rate_key": "INSTAGRAM_REEL", "quantity": 1},
                       {"rate_key": "INSTAGRAM_STORY", "quantity": 2}])
    lines = [("INSTAGRAM_REEL", 1), ("INSTAGRAM_STORY", 1), ("YOUTUBE_VIDEO", 1)]
    card = card_price(lines, rates, [combo], today=TODAY)
    assert card.units == [67000.0, 25000.0, 122000.0] and card.itemised == 214000.0
    assert card.total == 202000.0
    assert [(a.kind, a.label, a.amount) for a in card.adjustments] == [
        ("BUNDLE", "YouTube + Instagram combo", -12000.0)]
    assert card.itemised + sum(a.amount for a in card.adjustments) == card.total


def test_her_minimum_lifts_the_card_and_is_a_line_too():
    card = card_price([("INSTAGRAM_REEL", 1)], [rate("INSTAGRAM", "REEL", 7000)],
                      minimum=Decimal(9000), today=TODAY)
    assert (card.package, card.total) == (7000.0, 9000.0)
    assert [(a.kind, a.amount) for a in card.adjustments] == [("MINIMUM", 2000.0)]
    # A minimum below the card changes nothing.
    assert card_price([("INSTAGRAM_REEL", 1)], [rate("INSTAGRAM", "REEL", 7000)],
                      minimum=Decimal(5000), today=TODAY).adjustments == []


def test_a_bundle_covering_an_unrated_line_is_the_priced_line():
    combo = Row(name="Reel + Video", price_inr=Decimal(30000),
                items=[{"rate_key": "INSTAGRAM_REEL", "quantity": 1},
                       {"rate_key": "YOUTUBE_LONG_FORM", "quantity": 1}])
    card = card_price([("INSTAGRAM_REEL", 1), ("YOUTUBE_VIDEO", 1)],
                      [rate("INSTAGRAM", "REEL", 20000)], [combo], today=TODAY)
    assert card.units == [20000.0, None] and card.itemised is None and card.total == 30000.0
    [bundle] = card.adjustments
    assert bundle.covers_lines and 20000.0 + bundle.amount == 30000.0


def test_bundle_rows_are_read_by_format_or_by_deliverable():
    assert bundle_item_key("YOUTUBE_LONG_FORM") == bundle_item_key("YOUTUBE_VIDEO") == (
        "YOUTUBE", "VIDEO")
    assert bundle_item_key("YOUTUBE_SHORTS") == ("YOUTUBE", "SHORT")
    assert bundle_item_key("INSTAGRAM_POST_AND_STORY") == ("INSTAGRAM", "POST")
    assert bundle_item_key("INSTAGRAM_STORY") == ("INSTAGRAM", "STORY")
    assert bundle_item_key("YOUTUBE_LIVE") == ("YOUTUBE", "OTHER")
    assert bundle_item_key("CUSTOM:Podcast") == ("CUSTOM", "CUSTOM:Podcast")


def test_no_cap_still_gives_her_price():
    check = classify_price(Decimal(47000), Decimal(6300), None)
    assert check.band == PriceBand.NO_BUDGET and check.ask == Decimal(47000)
    assert check.budget is None and check.overrun_inr is None
    assert classify_price(None, None, None).ask is None


# ---- stored rows are re-read on every screen -----------------------------------------------


def _reprice(db, creator_id, amount: int) -> None:
    """Her Reel rate changes after the pair was scored (the stored row keeps the old ask)."""
    for row in db.scalars(select(RateCardItem).where(RateCardItem.creator_id == creator_id)):
        row.active = False
    db.add(RateCardItem(creator_id=creator_id, platform=Platform.INSTAGRAM, content_type="REEL",
                        rate_amount=Decimal(amount), currency="INR", active=True))
    db.commit()


def _stored_price(db, campaign_id, creator_id, direction=BRAND_TO_CREATOR) -> dict:
    row = db.scalar(select(MatchScore).where(
        MatchScore.campaign_id == campaign_id, MatchScore.creator_id == creator_id,
        MatchScore.direction == direction))
    return dict((row.components or {}).get("price") or {})


def test_every_brand_screen_reads_the_ask_from_todays_card_and_writes_nothing(db):
    """Kabita x "Introducing Detox tea": the stored row said 41,000 "Within budget"; her card says
    13,44,000, over the cap. The screens must show the card."""
    campaign, _, fits, *_ = disc.world(db)  # cap 18,000; her Reel 7,000
    service = DiscoveryService(db)
    user = disc.owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    kid = fits[0].id
    assert _stored_price(db, campaign.id, kid)["ask"] == 7000.0
    _reprice(db, kid, 25000)  # above the cap of 18,000

    row = next(r for r in service.recommendations(campaign.id, user).items
               if r.creator_id == kid)
    assert row.price.ask == 25000.0 and row.price.band in ("ABOVE_BUDGET", "OVER_LIMIT")
    assert row.price.budget == 18000.0 and row.price.overrun_inr == 7000.0
    banded = service.recommendations(campaign.id, user, price_band="WITHIN_BUDGET")
    assert kid not in {r.creator_id for r in banded.items}

    detail = service.match_detail(campaign.id, kid, user)  # E02
    assert detail.components["price"]["ask"] == 25000.0
    assert detail.terms.card_total == 25000.0
    assert service.creator_brand_view(campaign.id, kid, user).price.ask == 25000.0  # E04
    check = service.shortlist_check(campaign.id, user, [kid])  # E05's total
    assert check.total_ask == 25000.0
    # Read-only: the stored row keeps its old ask until the next run.
    assert _stored_price(db, campaign.id, kid)["ask"] == 7000.0


def test_her_opportunities_and_b12_read_the_ask_from_todays_card(db):
    campaign, _, fits, *_ = disc.world(db)
    service = DiscoveryService(db)
    kid = fits[0].id
    her = disc.as_user(db.get(type(fits[0]), kid).user_id, UserRole.CREATOR)
    service.refresh_for_creator(kid)
    assert _stored_price(db, campaign.id, kid, CREATOR_TO_BRAND)["ask"] == 7000.0
    _reprice(db, kid, 9000)
    feed = service.opportunities_for_user(her)
    card = next(c for c in feed.recommended + feed.worth_a_look
                if c["campaign_id"] == str(campaign.id))
    assert card["price"]["ask"] == 9000.0 and card["price"]["band"] == "WITHIN_BUDGET"
    mine = service.match_detail(campaign.id, kid, her)  # B12
    assert mine.components["price"] == {"band": "WITHIN_BUDGET", "ask": 9000.0}
    assert _stored_price(db, campaign.id, kid, CREATOR_TO_BRAND)["ask"] == 7000.0


def test_without_a_cap_every_screen_shows_her_price_with_no_band(db):
    campaign, _, fits, pricey, _ = disc.world(db)
    db.get(CampaignRequirement, campaign.id).max_rate_inr = None
    db.commit()
    service = DiscoveryService(db)
    user = disc.owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    rows = service.recommendations(campaign.id, user).items
    assert rows and all(r.price.band == "NO_BUDGET" for r in rows)
    asks = {r.creator_id: r.price.ask for r in rows}  # None before 1 Dec
    assert [asks[f.id] for f in fits] == [7000.0] * 3 and asks[pricey.id] == 900000.0
    assert all(r.price.overrun_inr is None and r.price.budget is None for r in rows)
    assert service.match_detail(campaign.id, fits[0].id, user).components["price"]["ask"] == 7000.0
    assert service.creator_brand_view(campaign.id, fits[0].id, user).price.ask == 7000.0
    assert service.shortlist_check(campaign.id, user, [f.id for f in fits]).total_ask == 21000.0


def test_b12_terms_carry_the_server_card_total_with_her_bundle(db):
    """Row 7: B12 used to add up the lines in the browser (2,14,000 for Harish) while C01 / C02
    said 2,02,000. The terms now carry the card total and the bundle line."""
    campaign, _, fits, *_ = disc.world(db)
    req = db.get(CampaignRequirement, campaign.id)
    req.deliverables = [{"content_type": "INSTAGRAM_REEL", "count": 2}]
    req.max_rate_inr = Decimal(50000)
    kid = fits[0].id
    db.add(RateCardBundle(creator_id=kid, name="Two reels", price_inr=Decimal(12000),
                          items=[{"rate_key": "INSTAGRAM_REEL", "quantity": 2}]))
    db.commit()
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, disc.owner(db, campaign))
    her = disc.as_user(db.get(type(fits[0]), kid).user_id, UserRole.CREATOR)
    terms = service.match_detail(campaign.id, kid, her).terms
    assert [(p.rate, p.total) for p in terms.price_lines] == [(7000.0, 14000.0)]
    assert terms.card_total == 12000.0
    assert [(a.kind, a.label, a.amount) for a in terms.price_adjustments] == [
        ("BUNDLE", "Two reels", -2000.0)]
    assert sum(p.total for p in terms.price_lines) + sum(
        a.amount for a in terms.price_adjustments) == terms.card_total
    # Her minimum lifts it, as on E01 (stretch_policy.effective_ask).
    db.get(CreatorPreference, kid).min_rate_inr = Decimal(15000)
    db.commit()
    again = service.match_detail(campaign.id, kid, her)
    assert again.terms.card_total == 15000.0 and again.components["price"]["ask"] == 15000.0


# ---- the BUDGET flag follows the re-read price --------------------------------------------


STALE_FLAG = ("Above budget, inside the suggested stretch: ask ₹41,000; budget ₹24,000; "
              "limit ₹47,000 (budget_stretch_v2); ₹17,000 (70.8%) over")


def test_a_stored_budget_flag_is_rebuilt_from_the_live_price():
    """Kabita x Ace Metro: the stored flag said ask 41,000 inside the stretch; her card is
    2,15,000, over the limit. Other reasons stay; no live price keeps the stored ones."""
    from app.schemas.discovery import ReviewReason
    from app.services.live_price import with_live_budget_reason

    stored = [ReviewReason(rule="AVAILABILITY", detail="Away 3 days"),
              ReviewReason(rule="BUDGET", detail=STALE_FLAG)]
    live = {"band": "OVER_LIMIT", "ask": 215000.0, "budget": 24000.0, "limit": 47000.0,
            "overrun_inr": 191000.0, "overrun_pct": 795.8, "strict": False}
    out = with_live_budget_reason(stored, live)
    assert [r.rule for r in out] == ["AVAILABILITY", "BUDGET"]
    assert out[1].detail == ("Over the limit: ask ₹215,000; budget ₹24,000; limit ₹47,000 "
                             "(budget_stretch_v2); ₹191,000 (795.8%) over")
    within = {**live, "band": "WITHIN_BUDGET", "ask": 20000.0, "overrun_inr": 0.0,
              "overrun_pct": 0.0}
    assert [r.rule for r in with_live_budget_reason(stored, within)] == ["AVAILABILITY"]
    no_cap = {"band": "NO_BUDGET", "ask": 215000.0, "budget": None}
    assert [r.rule for r in with_live_budget_reason(stored, no_cap)] == ["AVAILABILITY"]
    assert with_live_budget_reason(stored, None) == stored


def test_e01_and_e02_show_the_budget_flag_of_todays_price(db):
    campaign, _, fits, *_ = disc.world(db)  # cap 18,000; her Reel 7,000
    service = DiscoveryService(db)
    user = disc.owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    kid = fits[0].id
    row = db.scalar(select(MatchScore).where(MatchScore.campaign_id == campaign.id,
                                             MatchScore.creator_id == kid,
                                             MatchScore.direction == BRAND_TO_CREATOR))
    row.components = {**row.components, "review": [{"rule": "BUDGET", "detail": STALE_FLAG}]}
    db.commit()

    # Today's card is within the cap: the stale flag goes.
    listed = next(r for r in service.recommendations(campaign.id, user).items
                  if r.creator_id == kid)
    assert listed.review_reasons == []
    assert service.match_detail(campaign.id, kid, user).review_reasons == []

    _reprice(db, kid, 25000)  # above the cap: the flag says 25,000, not 41,000
    listed = next(r for r in service.recommendations(campaign.id, user).items
                  if r.creator_id == kid)
    [flag] = listed.review_reasons
    assert flag.rule == "BUDGET" and "ask ₹25,000; budget ₹18,000" in flag.detail
    assert "41,000" not in listed.reason
    [again] = service.match_detail(campaign.id, kid, user).review_reasons
    assert again.detail == flag.detail
    assert service.creator_brand_view(campaign.id, kid, user).review_reasons == [flag]
