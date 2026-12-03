"""0020_match_storage_slim: only the top pairs are stored, on every write path, and the pairs that
are not stored answer live with the same code.

- per campaign the top MATCHING_STORE_PER_CAMPAIGN ELIGIBLE creators (full-ranking ranks kept);
- per creator the top MATCHING_STORE_PER_CREATOR campaigns, also when only some campaigns are
  regenerated (her rows elsewhere compete for the places);
- publishing / regenerating one campaign (D08, POST generate) and her B11 Refresh follow the
  same rule, so the size cannot creep back;
- E02 / E04 for a pair outside the stored top: scored live, the same scores and evidence as when
  it is stored; "why not eligible" from the same rules;
- E03 reads the campaign's compact exclusion list from its summary (no live recompute of the
  list; the detail text of the page's rows comes from the rules for those creators only);
- E01 numbers the listed creators 1, 2, 3... and keeps the full-run rank;
- --yes-local is accepted only for 127.0.0.1 / localhost.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models.brand_profile import BrandProfile
from app.models.match_run import MatchCampaignSummary
from app.models.match_score import MatchScore
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND
from app.services import discovery as discovery_module
from app.services import match_storage as storage
from app.services.discovery import DiscoveryService
from scripts import discovery as cli
from tests.unit import test_discovery as d
from tests.unit import test_discovery_batch as batch
from tests.unit import test_eligibility_service as v3

db = d.db


@pytest.fixture(autouse=True)
def fresh_cache():
    discovery_module.clear_live_cache()
    yield
    discovery_module.clear_live_cache()


def count(db, *where) -> int:
    return db.scalar(select(func.count()).select_from(MatchScore).where(*where))


def limits(monkeypatch, *, campaign: int, creator: int) -> None:
    monkeypatch.setattr(settings, "matching_store_per_campaign", campaign)
    monkeypatch.setattr(settings, "matching_store_per_creator", creator)


# ---- the selection rules (pure) ------------------------------------------------------------


def test_the_campaign_keeps_its_top_eligible_with_their_full_ranks():
    ranked = [SimpleNamespace(eligibility_status=s, creator_id=i)
              for i, s in enumerate(["PASS", "REVIEW_REQUIRED", "PASS", "PASS", "PASS"])]
    picks = storage.campaign_selection(ranked, limit=3)
    assert [(rank, r.creator_id) for rank, r in picks] == [(1, 0), (3, 2), (4, 3)]
    assert storage.campaign_selection(ranked, limit=0) == []


def test_a_creator_keeps_her_best_campaigns_in_order():
    tops = storage.CreatorTops(key=lambda item: (-item,), limit=2)
    for score in (0.1, 0.9, 0.5, 0.7, 0.3, 0.8):
        tops.add("her", score)
    assert tops.top("her") == [0.9, 0.8] and tops.top("nobody") == []


def test_review_creators_have_their_own_places_and_never_take_an_eligible_one():
    ranked = [SimpleNamespace(eligibility_status=s, creator_id=i) for i, s in enumerate(
        ["REVIEW_REQUIRED", "REVIEW_REQUIRED", "PASS", "REVIEW_REQUIRED", "PASS"])]
    picks = storage.campaign_selection(ranked, limit=2, review_limit=2)
    assert [(rank, r.creator_id) for rank, r in picks] == [(1, 0), (2, 1), (3, 2), (5, 4)]
    assert [r.creator_id for _, r in storage.campaign_selection(ranked, 2, 0)] == [2, 4]


# ---- every write path follows the rule -------------------------------------------------------


def test_publishing_and_regenerating_a_campaign_store_only_its_top(db, monkeypatch):
    limits(monkeypatch, campaign=2, creator=5)
    campaign, _, fits, *_ = d.world(db)
    service = DiscoveryService(db)
    result = service.generate_for_campaign(campaign.id, d.owner(db, campaign))
    assert result.counts.eligible == 3 and result.counts.written["scores"] == 2
    assert count(db) == 2 and [i.rank for i in result.first_page.items] == [1, 2]
    summary = db.get(MatchCampaignSummary, campaign.id)
    assert summary.counts["eligible"] == 3 and summary.counts["stored"] == 2
    service.generate_for_campaign(campaign.id, d.owner(db, campaign))  # regenerate: no growth
    assert count(db) == 2


def test_her_refresh_stores_only_her_top_campaigns(db, monkeypatch):
    limits(monkeypatch, campaign=200, creator=1)
    campaign, other, fits = batch.two_campaigns(db)
    refreshed = DiscoveryService(db).refresh_for_creator(fits[0].id)
    assert refreshed.campaigns == 2 and refreshed.scored == 2
    rows = list(db.scalars(select(MatchScore).where(MatchScore.creator_id == fits[0].id)))
    assert [(r.direction, r.final_rank) for r in rows] == [(CREATOR_TO_BRAND, 1)]


def test_the_batch_caps_each_creator_also_when_only_some_campaigns_rerun(db, monkeypatch):
    limits(monkeypatch, campaign=200, creator=1)
    campaign, other, fits = batch.two_campaigns(db)
    report = cli.main(["generate-all", "--apply"], batch.deps(db))
    assert report["applied"]
    for fit in fits:
        assert count(db, MatchScore.creator_id == fit.id,
                     MatchScore.direction == CREATOR_TO_BRAND) == 1
    # regenerating one campaign: her row on the other campaign competes for the one place
    again = cli.main(["generate-all", "--apply", "--campaign", str(other.id)], batch.deps(db))
    assert again["applied"] and again["campaigns"] == 1
    for fit in fits:
        mine = list(db.scalars(select(MatchScore).where(
            MatchScore.creator_id == fit.id, MatchScore.direction == CREATOR_TO_BRAND)))
        assert len(mine) == 1 and mine[0].final_rank == 1


# ---- A1: only live campaigns hold a creator's places -----------------------------------------


def end(db, campaign) -> None:
    """The campaign ended yesterday (no longer live under the generate-all rule)."""
    today = datetime.now(UTC).date()
    campaign.starts_on, campaign.ends_on = today - timedelta(days=20), today - timedelta(days=1)
    db.commit()


def her_rows(db, creator_id) -> list[MatchScore]:
    return list(db.scalars(select(MatchScore).where(
        MatchScore.creator_id == creator_id, MatchScore.direction == CREATOR_TO_BRAND)
        .order_by(MatchScore.final_rank)))


def test_tops_on_an_ended_campaign_give_way_to_live_ones_on_regenerate(db, monkeypatch):
    limits(monkeypatch, campaign=200, creator=1)
    campaign, other, fits = batch.two_campaigns(db)
    assert cli.main(["generate-all", "--apply"], batch.deps(db))["applied"]
    holder = {her_rows(db, fit.id)[0].campaign_id for fit in fits}
    assert len(holder) == 1  # with one place, every fit holds the same (best) campaign
    ended = db.get(type(campaign), holder.pop())
    live = other if ended.id == campaign.id else campaign
    brand_side_before = count(db, MatchScore.direction == BRAND_TO_CREATOR,
                              MatchScore.campaign_id == ended.id)
    end(db, ended)

    report = cli.main(["generate-all", "--apply"], batch.deps(db))
    assert report["applied"] and report["campaigns"] == 1
    assert report["creator_rows"]["not_live_dropped"] == len(fits)
    for fit in fits:
        mine = her_rows(db, fit.id)
        assert [(r.campaign_id, r.final_rank) for r in mine] == [(live.id, 1)]
    # per-creator rows on the ended campaign are gone, its per-campaign (E01) rows are untouched
    assert count(db, MatchScore.direction == CREATOR_TO_BRAND,
                 MatchScore.campaign_id == ended.id) == 0
    assert count(db, MatchScore.direction == BRAND_TO_CREATOR,
                 MatchScore.campaign_id == ended.id) == brand_side_before > 0
    # B11 lists only the live campaign
    her = d.as_user(db.get(type(fits[0]), fits[0].id).user_id, d.UserRole.CREATOR)
    feed = DiscoveryService(db).opportunities_for_user(her)
    listed = {str(item["campaign_id"]) for item in [*feed.recommended, *feed.worth_a_look]}
    assert listed == {str(live.id)} and feed.total == 1


def test_before_the_fix_an_ended_row_would_have_kept_the_place(db, monkeypatch):
    """The 29 Nov bug: a partial run over the live campaign let her row on the ended campaign
    compete; now it never does, also in a partial --campaign run."""
    limits(monkeypatch, campaign=200, creator=1)
    campaign, other, fits = batch.two_campaigns(db)
    cli.main(["generate-all", "--apply"], batch.deps(db))
    ended = db.get(type(campaign), her_rows(db, fits[0].id)[0].campaign_id)
    live = other if ended.id == campaign.id else campaign
    end(db, ended)
    again = cli.main(["generate-all", "--apply", "--campaign", str(live.id)], batch.deps(db))
    assert again["applied"] and again["campaigns"] == 1
    for fit in fits:
        mine = her_rows(db, fit.id)
        assert len(mine) <= 1 and all(r.campaign_id == live.id for r in mine)
        assert [r.final_rank for r in mine] == [1]


def test_a_partial_run_keeps_every_creator_within_her_live_places(db, monkeypatch):
    limits(monkeypatch, campaign=200, creator=2)
    campaign, other, fits = batch.two_campaigns(db)
    cli.main(["generate-all", "--apply"], batch.deps(db))
    for fit in fits:
        assert len(her_rows(db, fit.id)) == 2
    cli.main(["generate-all", "--apply", "--campaign", str(campaign.id)], batch.deps(db))
    for fit in fits:
        mine = her_rows(db, fit.id)
        assert len(mine) == 2 and [r.final_rank for r in mine] == [1, 2]
        assert {r.campaign_id for r in mine} == {campaign.id, other.id}


def test_a_creator_outside_the_batch_loses_ended_rows_and_is_ranked_again(db, monkeypatch):
    limits(monkeypatch, campaign=200, creator=2)
    campaign, other, fits = batch.two_campaigns(db)
    cli.main(["generate-all", "--apply"], batch.deps(db))
    first = her_rows(db, fits[0].id)
    assert [r.final_rank for r in first] == [1, 2]
    ended = db.get(type(campaign), first[0].campaign_id)  # her rank-1 campaign ends
    end(db, ended)
    service = DiscoveryService(db)
    # a batch in which no creator scored anything (e.g. a run over a campaign nobody fits)
    result = service.write_creator_tops(service.new_creator_tops(), [], run_id=str(uuid4()))
    assert result["not_live_dropped"] == len(fits) and result["written"] == 0
    for fit in fits:
        mine = her_rows(db, fit.id)
        assert all(r.campaign_id != ended.id for r in mine)
        assert [r.final_rank for r in mine] == list(range(1, len(mine) + 1))
    assert count(db, MatchScore.direction == CREATOR_TO_BRAND,
                 MatchScore.campaign_id == ended.id) == 0


def test_the_dry_run_counts_ended_rows_and_deletes_nothing(db, monkeypatch):
    limits(monkeypatch, campaign=200, creator=1)
    campaign, other, fits = batch.two_campaigns(db)
    cli.main(["generate-all", "--apply"], batch.deps(db))
    ended = db.get(type(campaign), her_rows(db, fits[0].id)[0].campaign_id)
    end(db, ended)
    before = count(db)
    dry = cli.main(["generate-all"], batch.deps(db))
    assert dry["creator_rows"]["not_live_dropped"] == len(fits)
    assert count(db) == before


# ---- live answers equal the stored ones ------------------------------------------------------


def test_e02_for_an_unstored_pair_equals_the_stored_answer(db, monkeypatch):
    campaign, _, fits, *_ = d.world(db)
    user = d.owner(db, campaign)
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, user)
    last = db.scalar(select(MatchScore).order_by(MatchScore.final_rank.desc()))
    stored = service.match_detail(campaign.id, last.creator_id, user)
    assert stored.match_score_id is not None
    limits(monkeypatch, campaign=1, creator=5)
    discovery_module.clear_live_cache()
    service.generate_for_campaign(campaign.id, user)
    assert count(db) == 1 and db.scalar(select(MatchScore)).creator_id != last.creator_id
    live = service.match_detail(campaign.id, last.creator_id, user)
    assert live.match_score_id is None and live.rank is None and live.neighbours == []
    for field in ("status", "brand_side_score", "creator_side_score", "reciprocal_score",
                  "review_reasons", "verified", "content"):
        assert getattr(live, field) == getattr(stored, field), field
    assert [e.model_dump() for e in live.evidence] == [e.model_dump() for e in stored.evidence]
    strip = {"versions"}
    assert ({k: v for k, v in live.components.items() if k not in strip}
            == {k: v for k, v in stored.components.items() if k not in strip})


def test_e04_answers_live_and_e03_from_the_summary_with_the_same_rules(db, monkeypatch):
    limits(monkeypatch, campaign=1, creator=5)
    campaign, _, fits, pricey, abroad = d.world(db)
    user = d.owner(db, campaign)
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, user)
    left_out = service.creator_brand_view(campaign.id, pricey.id, user)
    assert left_out.excluded_by == ["BUDGET"] and left_out.status is None
    kept = db.scalar(select(MatchScore)).creator_id
    other = next(f for f in fits if f.id != kept)
    unstored = service.creator_brand_view(campaign.id, other.id, user)
    assert unstored.status == "eligible" and unstored.rank is None
    assert unstored.reciprocal_score is not None and unstored.excluded_by == []
    page = service.exclusions(campaign.id, user, outcome="FAIL")
    assert {(r.creator_id, r.rule) for r in page.items} == {(pricey.id, "BUDGET"),
                                                            (abroad.id, "GEOGRAPHY")}
    assert page.counts == {"BUDGET": {"FAIL": 1}, "GEOGRAPHY": {"FAIL": 1}}


def test_the_exclusion_list_stores_each_creator_once_and_reads_back():
    a, b, c = UUID(int=3), UUID(int=1), uuid4()
    stored = storage.exclusion_list({
        a: [("BUDGET", "FAIL"), ("GEOGRAPHY", "REVIEW")], b: [("BUDGET", "FAIL")],
        c: [("GEOGRAPHY", "REVIEW"), ("BUDGET", "FAIL")], UUID(int=9): []})
    groups = dict(stored["groups"])
    assert set(groups) == {"BUDGET:FAIL", "BUDGET:FAIL,GEOGRAPHY:REVIEW"}
    assert len(groups["BUDGET:FAIL,GEOGRAPHY:REVIEW"]) == 2 * storage.ID_CHARS
    assert sorted(storage.exclusion_entries(stored), key=str) == sorted([
        (a, "BUDGET", "FAIL"), (a, "GEOGRAPHY", "REVIEW"), (b, "BUDGET", "FAIL"),
        (c, "BUDGET", "FAIL"), (c, "GEOGRAPHY", "REVIEW")], key=str)
    assert storage.exclusion_entries(None) == []


def test_e03_reads_the_stored_list_and_details_only_its_page(db, monkeypatch):
    limits(monkeypatch, campaign=1, creator=5)
    campaign, _, fits, pricey, abroad = d.world(db)
    user = d.owner(db, campaign)
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, user)
    summary = db.get(MatchCampaignSummary, campaign.id)
    assert {e[0] for e in storage.exclusion_entries(summary.exclusions)} == {pricey.id,
                                                                            abroad.id}
    asked = []
    real = service._live_run

    def live_run(campaign_id, creator_ids=None):
        assert creator_ids is not None, "E03 must not evaluate the whole campaign"
        asked.append(sorted(creator_ids))
        return real(campaign_id, creator_ids)
    monkeypatch.setattr(service, "_live_run", live_run)
    page = service.exclusions(campaign.id, user, limit=1)
    assert page.total == 2 and len(page.items) == 1 and asked == [[page.items[0].creator_id]]
    assert page.items[0].detail  # the rule's reason, live for this one creator
    assert page.counts == {"BUDGET": {"FAIL": 1}, "GEOGRAPHY": {"FAIL": 1}}
    # the old eligibility_exclusions order: rule_code, outcome, creator_id
    assert [(r.rule, r.creator_id) for r in service.exclusions(campaign.id, user).items] == [
        ("BUDGET", pricey.id), ("GEOGRAPHY", abroad.id)]


def test_e01_numbers_the_listed_creators_and_keeps_the_full_rank(db, monkeypatch):
    limits(monkeypatch, campaign=5, creator=5)
    campaign, *_ = d.world(db)
    user = d.owner(db, campaign)
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, user)
    first = db.scalar(select(MatchScore).order_by(MatchScore.final_rank))
    first.final_rank = 7  # a full-run rank with gaps before it (e.g. review pairs above)
    db.commit()
    page = service.recommendations(campaign.id, user, limit=3)
    assert [(i.rank, i.position) for i in page.items] == [(2, 1), (3, 2), (7, 3)]
    assert page.listed == {"eligible": 3, "review": 0}
    second = service.recommendations(campaign.id, user, limit=2, offset=1)
    assert [(i.rank, i.position) for i in second.items] == [(3, 2), (7, 3)]


def test_an_unstored_creator_is_never_listed_on_e01(db, monkeypatch):
    limits(monkeypatch, campaign=1, creator=5)
    campaign, *_ = d.world(db)
    user = d.owner(db, campaign)
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, user)
    page = service.recommendations(campaign.id, user, limit=50)
    assert page.total == 1 and len(page.items) == 1
    assert page.totals == {"eligible": 3, "review": 0, "excluded": 2}


# ---- --yes-local -------------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "LOCALHOST"])
def test_yes_local_skips_the_phrase_on_a_local_database(db, host):
    batch.two_campaigns(db)
    report = cli.main(["generate-all", "--apply", "--yes-local"],
                      batch.deps(db, tty=False, answer="", target=(host, 54444, "/brandbridge")))
    assert report["applied"] and "refused" not in report and count(db) > 0


@pytest.mark.parametrize("host", ["aws-0-ap-south-1.pooler.supabase.com", "10.0.0.5",
                                  "127.0.0.1.example.com", None])
def test_yes_local_is_refused_for_any_other_host(db, host):
    batch.two_campaigns(db)
    report = cli.main(["generate-all", "--apply", "--yes-local"],
                      batch.deps(db, target=(host, 5432, "/postgres")))
    assert "127.0.0.1 or localhost" in report["refused"] and cli.exit_code(report) == 1
    assert not report["applied"] and count(db) == 0


def test_yes_local_needs_apply(db):
    batch.two_campaigns(db)
    report = cli.main(["generate-all", "--yes-local"],
                      batch.deps(db, target=("127.0.0.1", 54444, "/brandbridge")))
    assert report["refused"] and count(db) == 0


def test_the_brand_side_rows_never_exceed_the_cap(db, monkeypatch):
    limits(monkeypatch, campaign=2, creator=5)
    campaign, other, fits = batch.two_campaigns(db)
    db.get(BrandProfile, other.brand_profile_id).is_discoverable = True
    db.commit()
    cli.main(["generate-all", "--apply"], batch.deps(db))
    for camp in (campaign, other):
        assert count(db, MatchScore.campaign_id == camp.id,
                     MatchScore.direction == BRAND_TO_CREATOR) <= 2
    assert v3  # the shared world helpers
