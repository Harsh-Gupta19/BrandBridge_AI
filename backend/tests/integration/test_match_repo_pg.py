"""MatchRepository on PostgreSQL: the atomic replace against real constraints, the cascade from
match_scores to match_evidence, full-set totals, and a constant number of loader queries.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError

from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import EligibilityStatus
from app.models.match_evidence import MatchEvidence
from app.models.match_score import MatchScore
from app.repositories.match_repo import BRAND_TO_CREATOR, MatchRepository
from tests.integration import test_content_intelligence_cli_pg as base
from tests.integration.test_rubric_labelling_pg import _campaign, _creator

engine = base.engine
db = base.db
count = base.count


def _score(camp, creator, rank, status=EligibilityStatus.PASS):
    return MatchScore(
        campaign_id=camp.id, creator_id=creator.id, direction=BRAND_TO_CREATOR,
        eligibility_status=status, reciprocal_score=Decimal("0.5"), final_rank=rank,
        feature_version="feat-v2", model_version="scoring-v1", scoring_profile="LAUNCH",
    )


def _flag(camp, creator, rule="BUDGET", outcome="FAIL"):
    return EligibilityExclusion(campaign_id=camp.id, creator_id=creator.id, rule_code=rule,
                                rule_version="eligibility-v4", outcome=outcome)


def _fact():
    return MatchEvidence(kind="PRICE", label="Reel rate", value_numeric=Decimal("8000"))


def test_replace_is_atomic_against_a_real_constraint_and_evidence_follows_its_score(db):
    camp = _campaign(db, "train")
    a, b, c = (_creator(db, 20_000 + i, 8_000) for i in range(3))
    db.commit()
    repo = MatchRepository(db)
    written = repo.replace_scores(
        campaign_id=camp.id, direction=BRAND_TO_CREATOR,
        scores=[_score(camp, a, 1), _score(camp, b, 2, EligibilityStatus.REVIEW_REQUIRED)],
        evidence={(camp.id, a.id): [_fact(), _fact()], (camp.id, b.id): [_fact()]},
        exclusions=[_flag(camp, c), _flag(camp, b, "DEAL_MODEL", "REVIEW")],
    )
    db.commit()
    assert written == {"scores": 2, "evidence": 3, "exclusions": 2}

    too_long = _flag(camp, a, rule="X" * 49)  # rule_code is VARCHAR(48): fails after the deletes
    with pytest.raises(DBAPIError):
        repo.replace_scores(campaign_id=camp.id, direction=BRAND_TO_CREATOR,
                            scores=[_score(camp, c, 1)], exclusions=[too_long])
    # The savepoint put the previous set back; the session is still usable without a rollback.
    assert count(db, "match_scores") == 2 and count(db, "match_evidence") == 3
    assert repo.exclusion_counts_by_outcome(camp.id) == {
        "BUDGET": {"FAIL": 1}, "DEAL_MODEL": {"REVIEW": 1}}
    page = repo.page_scores(camp.id, BRAND_TO_CREATOR, "PASS", limit=1)
    assert [r.creator_id for r in page.rows] == [a.id]
    assert page.totals == {"PASS": 1, "REVIEW_REQUIRED": 1} and page.total == 2
    score, evidence = repo.get_pair(camp.id, a.id, BRAND_TO_CREATOR)
    assert score.final_rank == 1 and len(evidence) == 2 and score.computed_at is not None

    repo.replace_scores(campaign_id=camp.id, direction=BRAND_TO_CREATOR, scores=[])
    db.commit()
    assert count(db, "match_scores") == 0 and count(db, "match_evidence") == 0
    assert count(db, "eligibility_exclusions") == 0


def _loader_queries(db, creators):
    camp = _campaign(db, "train")
    ids = [_creator(db, 20_000 + i, 8_000).id for i in range(creators)]
    db.commit()
    camp_id = camp.id  # loaded here, so the reload after commit is not counted below
    repo = MatchRepository(db)
    statements = []

    def record(_conn, _cursor, statement, *_):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    bind = db.get_bind()
    sa.event.listen(bind, "before_cursor_execute", record)
    try:
        repo.campaign_context([camp_id])
        loaded = repo.creators(ids)
        repo.active_bundles_for(ids)
        repo.verified_accounts_for(ids, now=datetime.now(UTC))
        repo.signed_deals_for(ids, since=date(2025, 1, 1))
        repo.negotiations_for(ids)
        repo.creator_representations(ids)
        repo.campaign_representations([camp_id])
        repo.current_clusters_for(ids)
    finally:
        sa.event.remove(bind, "before_cursor_execute", record)
    assert len(loaded) == creators
    return len(statements)


def test_the_loaders_issue_a_constant_number_of_queries(db):
    # campaign_context is two queries (campaigns, then products); every other loader is one.
    assert _loader_queries(db, 3) == _loader_queries(db, 30) == 10
