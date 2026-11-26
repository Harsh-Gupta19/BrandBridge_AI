"""EligibilityV4Service on an in-memory SQLite database: facts loaded from the tables, FAIL and
REVIEW rows written with ``outcome``, a re-run replaces them, and the query count does not grow
with the number of creators.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import sessionmaker

from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_preference import CreatorPreference
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.social_account import SocialAccount
from app.services.eligibility import EligibilityError, EligibilityService
from app.services.eligibility_v4 import (
    EligibilityV4Error,
    EligibilityV4Service,
    Outcome,
    PairStatus,
)
from tests.unit import test_eligibility_service as v3
from tests.unit import test_match_repo as repo_tests

db = repo_tests.db


def _requirements(db, campaign) -> CampaignRequirement:
    return db.get(CampaignRequirement, campaign.id)


def _world(db):
    campaign = v3.campaign(db)
    fits = v3.creator(db, "fits")
    pricey = v3.creator(db, "pricey", rates=[("INSTAGRAM", "REEL", 900_000)])
    barter = v3.creator(db, "barter")
    db.get(CreatorPreference, barter.id).preferred_models = ["BARTER"]
    requirements = _requirements(db, campaign)
    requirements.collaboration_model = "PAID"
    requirements.content_types = ["REEL"]  # an older stored value: read as INSTAGRAM_REEL
    db.commit()
    return campaign, fits, pricey, barter


def test_run_writes_fail_and_review_rows_with_outcome_and_a_rerun_replaces_them(db):
    campaign, fits, pricey, barter = _world(db)
    run = EligibilityV4Service(db).run_for_campaign(campaign.id)
    assert run.rule_version == "eligibility-v4" and len(run.config_sha256) == 64
    assert run.status_of(fits.id) == PairStatus.ELIGIBLE
    assert run.status_of(pricey.id) == PairStatus.EXCLUDED
    assert run.status_of(barter.id) == PairStatus.REVIEW
    assert run.scorable == {fits.id, barter.id}

    rows = list(db.scalars(select(EligibilityExclusion)))
    assert sorted((r.creator_id == pricey.id, r.rule_code, r.outcome) for r in rows) == [
        (False, "DEAL_MODEL", "REVIEW"), (True, "BUDGET", "FAIL")]
    budget = next(r for r in rows if r.rule_code == "BUDGET")
    assert budget.rule_version == "eligibility-v4" and "ask ₹900,000" in budget.detail
    assert all(r.outcome in ("FAIL", "REVIEW") for r in rows)

    # the campaign now accepts barter: the re-run replaces the rows
    _requirements(db, campaign).collaboration_model = "BARTER"
    db.commit()
    again = EligibilityV4Service(db).run_for_campaign(campaign.id)
    assert again.status_of(barter.id) == PairStatus.ELIGIBLE
    assert again.status_of(fits.id) == PairStatus.REVIEW
    kept = list(db.scalars(select(EligibilityExclusion)))
    assert sorted(r.rule_code for r in kept) == ["BUDGET", "DEAL_MODEL", "DEAL_MODEL"]
    assert {r.creator_id for r in kept if r.rule_code == "DEAL_MODEL"} == {fits.id, pricey.id}


def test_a_dry_run_writes_nothing_and_an_unconfirmed_brief_is_refused(db):
    campaign, *_ = _world(db)
    EligibilityV4Service(db).run_for_campaign(campaign.id, persist=False)
    assert list(db.scalars(select(EligibilityExclusion))) == []
    draft = v3.campaign(db, confirmed=False)
    db.commit()
    with pytest.raises(EligibilityV4Error, match="hasn't been checked"):
        EligibilityV4Service(db).run_for_campaign(draft.id)


def test_the_earlier_entry_point_runs_v4(db):
    campaign, fits, pricey, _ = _world(db)
    run = EligibilityService(db).run_for_campaign(campaign.id)
    assert run.rule_version == "eligibility-v4" and run.status_of(pricey.id) == PairStatus.EXCLUDED
    assert {r.outcome for r in db.scalars(select(EligibilityExclusion))} == {"FAIL", "REVIEW"}
    # the v3 engine is still there for the label cards and the shadow comparison
    old = EligibilityService(db).run_v3(campaign.id)
    assert old.rule_version == "eligibility-v3" and pricey.id in old.excluded
    draft = v3.campaign(db, confirmed=False)
    db.commit()
    with pytest.raises(EligibilityError):
        EligibilityService(db).run_for_campaign(draft.id)


def test_facts_come_from_the_tables_and_oauth_is_only_a_badge(db):
    campaign, fits, _, _ = _world(db)
    account = db.scalar(select(SocialAccount).where(SocialAccount.profile_id == fits.id))
    service = EligibilityV4Service(db)
    facts = service.campaign_facts([campaign.id])[campaign.id]
    assert facts.content_types == ["INSTAGRAM_REEL"] and facts.collaboration_model == "PAID"
    before = service.run_for_campaign(campaign.id, persist=False).pairs[fits.id]

    account.verified_by_oauth = True
    account.sync_status = "SUCCESS"
    account.token_expires_at = datetime.now(UTC) + timedelta(days=30)
    db.commit()
    after = service.run_for_campaign(campaign.id, persist=False).pairs[fits.id]
    assert before.status == after.status == PairStatus.ELIGIBLE
    assert [o.outcome for o in before.outcomes] == [o.outcome for o in after.outcomes]
    source = lambda result: next(  # noqa: E731
        e.source for o in result.outcomes if o.code == "PLATFORM" for e in o.evidence
        if e.kind == "ACCOUNT")
    assert (source(before), source(after)) == ("public", "oauth")
    reach = next(o for o in after.outcomes if o.code == "FOLLOWERS")
    assert reach.outcome == Outcome.SKIPPED or reach.evidence[0].value_numeric == Decimal(30000)


def _queries(creators: int) -> int:
    engine = repo_tests.make_engine()
    statements: list[str] = []
    with sessionmaker(autocommit=False, autoflush=False, bind=engine)() as db:
        campaign = v3.campaign(db)
        people = [v3.creator(db, f"c{i}") for i in range(creators)]
        repo_tests.enrich(db, campaign, people)
        campaign_id = campaign.id
        db.expire_all()
        event.listen(engine, "before_cursor_execute",
                     lambda _c, _cur, statement, *_: statements.append(statement))
        run = EligibilityV4Service(db).run_for_campaign(campaign_id, persist=False)
        assert len(run.pairs) == creators
    engine.dispose()
    return len(statements)


def test_the_run_issues_the_same_number_of_queries_for_3_and_30_creators():
    few, many = _queries(3), _queries(30)
    assert few == many and few <= 15, (few, many)
