"""Batch generation (scripts/discovery.py generate-all) and the generate timeout on D08 confirm:
a dry run writes nothing, a re-run replaces cleanly, both directions are equal, --apply needs the
typed confirmation and refuses the LOCAL COPY; past the timeout the confirmation stands and the
set reads "not_generated". The pool is recorded in components.versions.
"""

from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import func, select

from app.models.brand_profile import BrandProfile
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.match_evidence import MatchEvidence
from app.models.match_score import MatchScore
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND
from app.services import discovery
from app.services.discovery import DiscoveryService
from scripts import discovery as cli
from tests.unit import test_discovery as d
from tests.unit import test_eligibility_service as v3

db = d.db
THROWAWAY = ("127.0.0.1", 55441, "/brandbridge_throwaway")


def deps(db, *, answer="write matches", tty=True, target=THROWAWAY, out=None):
    @contextmanager
    def session(*_a, **_k):
        yield db

    return cli.Deps(session=session, input=lambda prompt: answer, isatty=lambda: tty,
                    out=out or (lambda text: None), target=lambda: target)


def count(db, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where))


def two_campaigns(db):
    campaign, brand, fits, pricey, abroad = d.world(db)
    other = v3.campaign(db)
    db.get(BrandProfile, other.brand_profile_id).is_discoverable = True
    db.commit()
    return campaign, other, fits


def test_the_dry_run_counts_and_writes_nothing(db):
    campaign, other, fits = two_campaigns(db)
    report = cli.main(["generate-all"], deps(db))
    assert report["dry_run"] and not report["applied"] and report["campaigns"] == 2
    assert report["live_campaigns"] == 2 and report["not_live"] == []
    assert report["would_write"]["scores"] == report["totals"]["scores"] > 0
    assert report["totals"]["scores"] == 2 * (report["totals"]["eligible"]
                                              + report["totals"]["review"])
    assert count(db, MatchScore) == count(db, MatchEvidence) == count(db, EligibilityExclusion) == 0
    only = cli.main(["generate-all", "--campaign", str(campaign.id)], deps(db))
    assert only["campaigns"] == 1


def test_apply_writes_both_directions_equal_and_a_rerun_replaces_cleanly(db):
    campaign, other, fits = two_campaigns(db)
    report = cli.main(["generate-all", "--apply"], deps(db))
    assert report["applied"] and report["written"]["scores"] == count(db, MatchScore)
    run_id = report["run_id"]
    rows = list(db.scalars(select(MatchScore)))
    assert {r.components["versions"]["run_id"] for r in rows} == {run_id}
    pairs = {}
    for row in rows:
        pairs.setdefault((row.campaign_id, row.creator_id), {})[row.direction] = row
    assert pairs and all(set(p) == {BRAND_TO_CREATOR, CREATOR_TO_BRAND} for p in pairs.values())
    for both in pairs.values():
        brand, creator = both[BRAND_TO_CREATOR], both[CREATOR_TO_BRAND]
        for column in ("brand_side_score", "creator_side_score", "reciprocal_score"):
            assert getattr(brand, column) == getattr(creator, column)
        strip = lambda feats: [{k: v for k, v in f.items() if k != "evidence_ids"}  # noqa: E731
                               for f in feats]
        for side in ("brand", "creator"):
            assert strip(brand.components[side]) == strip(creator.components[side])
    # creator-side ranks: per creator, 1..n by Sr
    for creator in fits:
        mine = sorted((r for r in rows if r.creator_id == creator.id
                       and r.direction == CREATOR_TO_BRAND), key=lambda r: r.final_rank)
        assert [r.final_rank for r in mine] == list(range(1, len(mine) + 1))
        assert [r.reciprocal_score for r in mine] == sorted(
            (r.reciprocal_score for r in mine), reverse=True)
    assert report["creator_rows_ranked"] == count(db, MatchScore,
                                                  MatchScore.direction == CREATOR_TO_BRAND)
    exclusions = count(db, EligibilityExclusion)
    assert exclusions == report["written"]["exclusions"]  # written once, not per direction
    before = (count(db, MatchScore), count(db, MatchEvidence), exclusions)
    again = cli.main(["generate-all", "--apply"], deps(db))
    after = (count(db, MatchScore), count(db, MatchEvidence), count(db, EligibilityExclusion))
    assert after == before and again["run_id"] != run_id
    assert {r.components["versions"]["run_id"] for r in db.scalars(select(MatchScore))} == {
        again["run_id"]}
    # the feeds read what the batch wrote
    her = d.as_user(db.get(type(fits[0]), fits[0].id).user_id, d.UserRole.CREATOR)
    feed = DiscoveryService(db).opportunities_for_user(her)
    assert feed.total == 2 and not feed.staleness.stale  # both live campaigns


def test_apply_needs_the_typed_confirmation_and_refuses_the_local_copy(db):
    two_campaigns(db)
    local = cli.main(["generate-all", "--apply"], deps(db, target=cli.LOCAL_COPY))
    assert "LOCAL COPY" in local["refused"] and cli.exit_code(local) == 1
    assert cli.main(["generate-all", "--apply"], deps(db, answer="yes"))["refused"]
    assert cli.main(["generate-all", "--apply"], deps(db, tty=False))["refused"]
    assert count(db, MatchScore) == 0
    dry = cli.main(["generate-all"], deps(db, target=cli.LOCAL_COPY))  # a dry run is allowed
    assert "refused" not in dry and cli.exit_code(dry) == 0


def test_the_pool_is_recorded_in_the_versions(db):
    campaign, *_ = d.world(db)
    DiscoveryService(db).generate_for_campaign(campaign.id, d.owner(db, campaign))
    versions = db.scalars(select(MatchScore)).first().components["versions"]
    assert versions["pool"] == "discoverable creators, best account on INSTAGRAM"
    assert versions["pool_size"] == 5  # every discoverable creator with a count, excluded ones too


def test_past_the_timeout_the_confirmation_stands_and_the_set_reads_not_generated(db):
    campaign, *_ = d.world(db)
    user = d.owner(db, campaign)
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, user)
    assert count(db, MatchScore) == 3
    assert discovery.generate_after_confirm(db, campaign.id, user, timeout=-1) == "timeout"
    assert count(db, MatchScore) == count(db, EligibilityExclusion) == 0
    page = service.recommendations(campaign.id, user)
    assert page.staleness.reasons == ["not_generated"] and page.items == []
    assert discovery.generate_after_confirm(db, campaign.id, user, timeout=60) == "generated"
    assert count(db, MatchScore) == 3
    from app.core.config import settings

    assert settings.matching_generate_timeout_seconds == 10.0
