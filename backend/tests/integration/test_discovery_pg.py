"""DiscoveryService on PostgreSQL: generate and refresh write through the real column types
(NUMERIC(6,5) scores, JSONB components, evidence with provenance), the same pair scores the same
in both directions, and a second run replaces the set.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from datetime import UTC, datetime
from decimal import Decimal

import sqlalchemy as sa

from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.enums import CampaignStatus, UserRole
from app.models.match_score import MatchScore
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND
from app.services.discovery import DiscoveryService
from tests.integration import test_content_intelligence_cli_pg as base
from tests.integration.test_rubric_labelling_pg import _campaign, _creator

engine = base.engine
db = base.db
count = base.count


def _live(db):
    camp = _campaign(db, "train")
    camp.status = CampaignStatus.PUBLISHED
    brand = db.get(BrandProfile, camp.brand_profile_id)
    brand.is_discoverable = True
    requirements = db.get(CampaignRequirement, camp.id)
    requirements.confirmed_at = datetime.now(UTC)
    requirements.max_rate_inr = Decimal(10_000)
    requirements.min_followers = 10_000
    creators = [_creator(db, 20_000 + 5_000 * i, 6_000 + 1_000 * i) for i in range(3)]
    pricey = _creator(db, 30_000, 90_000)
    db.commit()
    return camp, brand, creators, pricey


def test_generate_and_refresh_write_the_same_pair_the_same_way(db):
    camp, brand, creators, pricey = _live(db)
    owner = User(id=brand.user_id, roles=[UserRoleRow(role=UserRole.BRAND)])
    service = DiscoveryService(db)
    result = service.generate_for_campaign(camp.id, owner)
    assert result.counts.excluded == 1 and result.counts.excluded_by_rule == {"BUDGET": 1}
    assert count(db, "match_scores") == 3
    # 0020: the evidence is one JSONB per row, the versions once per run, a summary per campaign
    assert count(db, "match_evidence") == 0 == count(db, "eligibility_exclusions")
    assert db.scalar(sa.text("select sum(jsonb_array_length(evidence)) from match_scores")) == (
        result.counts.written["evidence"]) > 0
    assert db.scalar(sa.text(
        "select counts->'excluded_by_rule'->>'BUDGET' from match_campaign_summaries")) == "1"
    stored = db.execute(sa.text(
        "select r.versions->>'encoder_revision', r.versions->>'run_id' "
        "from match_scores m join match_runs r on r.run_id = m.run_id")).all()
    assert {row for row in stored} == {("fd1525a9fd15316a2d503bf26ab031a61d056e98",
                                        result.run_id)}

    refreshed = service.refresh_for_creator(creators[1].id)
    assert refreshed.scored == 1
    pair = {r.direction: r for r in db.scalars(sa.select(MatchScore).where(
        MatchScore.campaign_id == camp.id, MatchScore.creator_id == creators[1].id))}
    assert set(pair) == {BRAND_TO_CREATOR, CREATOR_TO_BRAND}
    for column in ("brand_side_score", "creator_side_score", "reciprocal_score"):
        assert getattr(pair[BRAND_TO_CREATOR], column) == getattr(pair[CREATOR_TO_BRAND], column)
        assert getattr(pair[BRAND_TO_CREATOR], column).as_tuple().exponent >= -5

    again = service.generate_for_campaign(camp.id, owner)
    assert count(db, "match_scores", f"direction = '{BRAND_TO_CREATOR}'") == 3
    assert count(db, "match_scores", f"run_id = '{again.run_id}'") == 3
    page = service.recommendations(camp.id, owner, status="all")
    assert page.total == 3 and page.totals["excluded"] == 1
    assert page.totals["eligible"] + page.totals["review"] == 3
    assert not page.staleness.stale
    assert db.get(Campaign, camp.id) is not None
