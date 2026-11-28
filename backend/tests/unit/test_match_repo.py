"""MatchRepository on an in-memory SQLite database: the atomic replace of a stored set, paging with
full-set totals, the pair with its evidence, counts by rule x outcome, and the bulk loaders (a
constant number of queries for 3 and for 30 creators).

    pytest tests/unit/test_match_repo.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.database.base import Base
from app.models.brand_product import BrandProduct
from app.models.collaboration import Collaboration
from app.models.creator_content_cluster import CreatorContentCluster
from app.models.creator_representation import CreatorRepresentation
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import (
    CollaborationStatus,
    DataProvenance,
    EligibilityStatus,
    InitiatedBy,
    Platform,
    ProposalStatus,
)
from app.models.match_evidence import MatchEvidence
from app.models.match_score import MatchScore
from app.models.proposal import Proposal
from app.models.rate_card_bundle import RateCardBundle
from app.models.search_representation import CampaignRepresentation
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND, MatchRepository
from app.services.eligibility import EligibilityService
from tests.unit import test_eligibility_service as base

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
VECTOR = [1.0] + [0.0] * 383


TABLES = base.TABLES | {
    "brand_products", "rate_card_bundles", "proposals", "collaborations", "match_scores",
    "match_evidence", "match_runs", "match_campaign_summaries", "creator_representations",
    "campaign_representations",
    "creator_content_clusters", "model_versions",
}


def make_engine():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )

    Base.metadata.create_all(
        engine, tables=[t for name, t in Base.metadata.tables.items() if name in TABLES]
    )
    return engine


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = make_engine()
    with sessionmaker(autocommit=False, autoflush=False, bind=engine)() as session:
        yield session
    engine.dispose()


def score(campaign_id, creator_id, direction=BRAND_TO_CREATOR, *, rank=None, value="0.5",
          status=EligibilityStatus.PASS) -> MatchScore:
    return MatchScore(
        campaign_id=campaign_id, creator_id=creator_id, direction=direction,
        eligibility_status=status, reciprocal_score=Decimal(value), final_rank=rank,
        feature_version="feat-v2", model_version="scoring-v1", scoring_profile="LAUNCH",
        components={"versions": {"run_id": "r1"}},
    )


def fact(kind="PRICE", label="Reel rate", number="7000") -> MatchEvidence:
    return MatchEvidence(kind=kind, label=label, value_numeric=Decimal(number),
                         provenance=DataProvenance.CREATOR_PROVIDED,
                         source_table="rate_card_items", source_id=uuid4())


def flag(campaign_id, creator_id, rule="BUDGET", outcome="FAIL") -> EligibilityExclusion:
    return EligibilityExclusion(campaign_id=campaign_id, creator_id=creator_id, rule_code=rule,
                                rule_version="eligibility-v4", detail="ask 25000 > limit 20000",
                                confidence=Decimal("1"), outcome=outcome)


def count(db, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where))


def world(db, creators=3):
    camp = base.campaign(db)
    people = [base.creator(db, f"c{i}") for i in range(creators)]
    db.commit()
    return camp, people


# ---- replace_scores ---------------------------------------------------------------------------


def test_replace_scores_swaps_the_set_with_its_evidence_and_exclusions(db):
    camp, (a, b, c) = world(db)
    repo = MatchRepository(db)
    first = repo.replace_scores(
        campaign_id=camp.id, direction=BRAND_TO_CREATOR,
        scores=[score(camp.id, a.id, rank=1), score(camp.id, b.id, rank=2)],
        evidence={(camp.id, a.id): [fact(), fact("REACH", "Followers", "30000")]},
        exclusions=[flag(camp.id, c.id), flag(camp.id, b.id, "DEAL_MODEL", "REVIEW")],
    )
    db.commit()
    assert first == {"scores": 2, "evidence": 2, "exclusions": 2}
    stored, evidence = repo.get_pair(camp.id, a.id, BRAND_TO_CREATOR)
    assert stored.final_rank == 1 and stored.components["versions"]["run_id"] == "r1"
    assert [e.kind for e in evidence] == ["PRICE", "REACH"]
    assert all(e.match_score_id == stored.id and e.source_table == "rate_card_items"
               for e in evidence)

    repo.replace_scores(campaign_id=camp.id, direction=BRAND_TO_CREATOR,
                        scores=[score(camp.id, c.id, rank=1)],
                        evidence={(camp.id, c.id): [fact()]}, exclusions=[])
    db.commit()
    assert count(db, MatchScore) == 1 and count(db, MatchEvidence) == 1
    assert count(db, EligibilityExclusion) == 0
    assert repo.get_pair(camp.id, a.id, BRAND_TO_CREATOR) is None
    assert repo.get_pair(camp.id, c.id, BRAND_TO_CREATOR)[0].final_rank == 1


def test_replace_scores_is_atomic_an_injected_failure_keeps_the_previous_set(db, monkeypatch):
    camp, (a, b, c) = world(db)
    repo = MatchRepository(db)
    repo.replace_scores(campaign_id=camp.id, direction=BRAND_TO_CREATOR,
                        scores=[score(camp.id, a.id, rank=1, value="0.9")],
                        evidence={(camp.id, a.id): [fact()]}, exclusions=[flag(camp.id, b.id)])
    db.commit()
    other = base.campaign(db)  # the caller's own work in the same transaction
    db.flush()

    insert = repo._insert

    def fail_on_exclusions(model, rows):
        if model is EligibilityExclusion:
            raise RuntimeError("injected")
        insert(model, rows)

    monkeypatch.setattr(repo, "_insert", fail_on_exclusions)
    with pytest.raises(RuntimeError, match="injected"):
        repo.replace_scores(campaign_id=camp.id, direction=BRAND_TO_CREATOR,
                            scores=[score(camp.id, c.id, rank=1)], evidence={},
                            exclusions=[flag(camp.id, a.id)])
    # No rollback by the caller: the savepoint already put the previous set back.
    stored, evidence = repo.get_pair(camp.id, a.id, BRAND_TO_CREATOR)
    assert stored.reciprocal_score == Decimal("0.9") and len(evidence) == 1
    assert repo.get_pair(camp.id, c.id, BRAND_TO_CREATOR) is None
    assert [(e.creator_id, e.rule_code) for e in repo.list_exclusions(camp.id)] == [
        (b.id, "BUDGET")]
    assert db.get(type(other), other.id) is not None  # the caller's work is still there
    db.commit()
    assert count(db, MatchScore) == 1 and count(db, MatchEvidence) == 1


def test_replace_scores_refuses_rows_outside_the_set(db):
    camp, (a, b, _) = world(db)
    other = base.campaign(db)
    db.commit()
    repo = MatchRepository(db)
    ok = dict(campaign_id=camp.id, direction=BRAND_TO_CREATOR)
    for kwargs, words in (
        (dict(direction=BRAND_TO_CREATOR, scores=[]), "exactly one"),
        (dict(campaign_id=camp.id, creator_id=a.id, direction=BRAND_TO_CREATOR, scores=[]),
         "exactly one"),
        (dict(campaign_id=camp.id, direction="SIDEWAYS", scores=[]), "Unknown direction"),
        ({**ok, "scores": [score(other.id, a.id)]}, "outside the set"),
        ({**ok, "scores": [score(camp.id, a.id, CREATOR_TO_BRAND)]}, "outside the set"),
        ({**ok, "scores": [score(camp.id, a.id), score(camp.id, a.id)]}, "same pair"),
        ({**ok, "scores": [], "evidence": {(camp.id, a.id): [fact()]}}, "no score"),
        ({**ok, "scores": [], "exclusions": [flag(other.id, a.id)]}, "outside the set"),
        ({**ok, "scores": [], "exclusions": [flag(camp.id, a.id, outcome=None)]}, "outcome"),
        ({**ok, "scores": [], "exclusions": [flag(camp.id, a.id, outcome="MAYBE")]}, "outcome"),
    ):
        with pytest.raises(ValueError, match=words):
            repo.replace_scores(**kwargs)
    assert count(db, MatchScore) == 0 and count(db, EligibilityExclusion) == 0


def test_the_two_directions_and_scopes_do_not_touch_each_other(db):
    camp, (a, b, _) = world(db)
    other = base.campaign(db)
    db.commit()
    repo = MatchRepository(db)
    repo.replace_scores(campaign_id=camp.id, direction=BRAND_TO_CREATOR,
                        scores=[score(camp.id, a.id), score(camp.id, b.id)],
                        exclusions=[flag(camp.id, a.id, "DEAL_MODEL", "REVIEW"),
                                    flag(camp.id, b.id)])
    repo.replace_scores(campaign_id=other.id, direction=BRAND_TO_CREATOR,
                        scores=[score(other.id, b.id)], exclusions=[flag(other.id, b.id)])
    # Opportunities for creator a, over the one campaign she was evaluated against.
    repo.replace_scores(creator_id=a.id, direction=CREATOR_TO_BRAND,
                        scores=[score(camp.id, a.id, CREATOR_TO_BRAND)],
                        exclusions=[flag(camp.id, a.id, "WORKLOAD", "REVIEW")])
    db.commit()
    assert count(db, MatchScore, MatchScore.direction == BRAND_TO_CREATOR) == 3
    assert count(db, MatchScore, MatchScore.direction == CREATOR_TO_BRAND) == 1
    # Her rows for that campaign were replaced; b's row and the other campaign's row stay.
    assert sorted((e.creator_id == a.id, e.rule_code) for e in repo.list_exclusions(camp.id)) == [
        (False, "BUDGET"), (True, "WORKLOAD")]
    assert len(repo.list_exclusions(other.id)) == 1
    # A campaign re-run replaces only its own direction.
    repo.replace_scores(campaign_id=camp.id, direction=BRAND_TO_CREATOR, scores=[])
    db.commit()
    assert count(db, MatchScore, MatchScore.campaign_id == camp.id) == 1
    assert repo.get_pair(camp.id, a.id, CREATOR_TO_BRAND) is not None


# ---- page_scores, exclusion counts -----------------------------------------------------------


def test_page_scores_totals_come_from_the_full_set(db):
    camp, people = world(db, creators=7)
    statuses = [EligibilityStatus.PASS] * 4 + [EligibilityStatus.REVIEW_REQUIRED] * 2 + [
        EligibilityStatus.FAIL]
    ranked = [score(camp.id, p.id, rank=i + 1 if s != EligibilityStatus.FAIL else None,
                    value=str(Decimal("0.9") - Decimal(i) / 10), status=s)
              for i, (p, s) in enumerate(zip(people, statuses, strict=True))]
    repo = MatchRepository(db)
    repo.replace_scores(campaign_id=camp.id, direction=BRAND_TO_CREATOR, scores=ranked)
    other = base.campaign(db)
    repo.replace_scores(campaign_id=other.id, direction=BRAND_TO_CREATOR,
                        scores=[score(other.id, people[0].id, rank=1)])
    db.commit()
    totals = {"PASS": 4, "REVIEW_REQUIRED": 2, "FAIL": 1}

    page = repo.page_scores(camp.id, BRAND_TO_CREATOR, limit=2, offset=2)
    assert [r.final_rank for r in page.rows] == [3, 4]
    assert page.totals == totals and page.total == 7

    filtered = repo.page_scores(camp.id, BRAND_TO_CREATOR, "REVIEW_REQUIRED", limit=1, offset=0)
    assert [r.final_rank for r in filtered.rows] == [5]
    assert filtered.totals == totals and filtered.total == 7  # not the filter, not the page

    everyone = repo.page_scores(camp.id, BRAND_TO_CREATOR, limit=50)
    assert [r.final_rank for r in everyone.rows] == [1, 2, 3, 4, 5, 6, None]  # unranked last
    empty = repo.page_scores(camp.id, CREATOR_TO_BRAND)
    assert empty.rows == [] and empty.totals == {} and empty.total == 0


def test_exclusion_counts_by_rule_and_outcome_ignore_rows_from_before_0018(db):
    camp, (a, b, c) = world(db)
    repo = MatchRepository(db)
    repo.replace_scores(
        campaign_id=camp.id, direction=BRAND_TO_CREATOR, scores=[],
        exclusions=[flag(camp.id, a.id), flag(camp.id, b.id), flag(camp.id, c.id, outcome="REVIEW"),
                    flag(camp.id, a.id, "DEAL_MODEL", "REVIEW")],
    )
    db.add(flag(camp.id, b.id, "GEOGRAPHY", outcome=None))  # a legacy row
    db.commit()
    assert repo.exclusion_counts_by_outcome(camp.id) == {
        "BUDGET": {"FAIL": 2, "REVIEW": 1}, "DEAL_MODEL": {"REVIEW": 1}}
    # The earlier method still counts every row per rule, as the current code expects.
    assert repo.exclusion_counts(camp.id) == {"BUDGET": 3, "DEAL_MODEL": 1, "GEOGRAPHY": 1}
    assert repo.exclusion_counts_by_outcome(uuid4()) == {}


# ---- bulk loaders -----------------------------------------------------------------------------


def enrich(db, camp, people):
    """Everything the loaders read, for every creator."""
    product = BrandProduct(brand_id=camp.brand_profile_id, name="Ragi chips",
                           category="food_and_cooking")
    retired = BrandProduct(brand_id=camp.brand_profile_id, name="Old line", status="RETIRED",
                           retired_at=NOW)
    db.add_all([product, retired])
    db.flush()
    camp.product_id = product.id
    db.add(CampaignRepresentation(
        campaign_id=camp.id, embedding=VECTOR, source_text="t", source_hash="h",
        encoder_name="e5", encoder_revision="r", recipe_version="v", embedding_role="passage",
        representation_version="1", is_current=True))
    earlier = base.campaign(db)
    for i, person in enumerate(people):
        db.add(RateCardBundle(creator_id=person.id, name="Launch pack", price_inr=Decimal(9000),
                              items=[{"platform": "INSTAGRAM", "content_type": "REEL", "count": 2}],
                              active=True))
        db.add(RateCardBundle(creator_id=person.id, name="Old", price_inr=Decimal(1), items=[],
                              active=False))
        account = SocialAccount(
            profile_id=person.id, profile_kind=InitiatedBy.CREATOR, platform=Platform.YOUTUBE,
            external_account_id=f"yt-{person.id}", handle=f"yt{i}", verified_by_oauth=True,
            sync_status="SUCCESS", token_expires_at=NOW + timedelta(days=30),
            data_provenance=DataProvenance.AUTHORIZED_API)
        expired = SocialAccount(
            profile_id=person.id, profile_kind=InitiatedBy.CREATOR, platform=Platform.BLUESKY,
            external_account_id=f"bs-{person.id}", handle=f"bs{i}", verified_by_oauth=True,
            sync_status="SUCCESS", token_expires_at=NOW - timedelta(days=1),
            data_provenance=DataProvenance.AUTHORIZED_API)
        db.add_all([account, expired])
        db.flush()
        for days, followers in ((30, 10), (0, 5000 + i)):
            db.add(SocialMetricSnapshot(
                social_account_id=account.id, captured_at=NOW - timedelta(days=days),
                followers=followers, data_provenance=DataProvenance.AUTHORIZED_API))
        signed = Proposal(campaign_id=earlier.id, creator_profile_id=person.id,
                          status=ProposalStatus.ACCEPTED, initiated_by=InitiatedBy.BRAND,
                          collaboration_model="PAID")
        talking = Proposal(campaign_id=camp.id, creator_profile_id=person.id,
                           status=ProposalStatus.COUNTER_OFFER, initiated_by=InitiatedBy.BRAND,
                           collaboration_model="PAID")
        gone = Proposal(campaign_id=camp.id, creator_profile_id=person.id,
                        status=ProposalStatus.WITHDRAWN, initiated_by=InitiatedBy.CREATOR,
                        collaboration_model="PAID")
        db.add_all([signed, talking, gone])
        db.flush()
        db.add(Collaboration(
            accepted_proposal_id=signed.id, campaign_id=earlier.id, creator_id=person.id,
            brand_id=earlier.brand_profile_id, status=CollaborationStatus.ACTIVE,
            starts_on=date(2026, 11, 1), ends_on=date(2026, 12, 15)))
        db.add(CreatorRepresentation(
            creator_id=person.id, representation_version="1", encoder_name="e5",
            encoder_revision="r", recipe_version="v", embedding_role="passage",
            overall_embedding=VECTOR, is_current=True))
        for label, share, current in (("Food", "0.6", True), ("Travel", "0.3", True),
                                      ("Old area", "0.9", False)):
            db.add(CreatorContentCluster(
                creator_id=person.id, label=label, share=Decimal(share), embedding=VECTOR,
                label_source="OUTPUT01", is_current=current,
                engagement={"median_views": 1200}))
        person.content_analysis = {"output01": {"completed_posts": 12}}
    db.commit()
    return product


def load_everything(db, camp, creator_ids):
    """Every loader the pair engine uses for one campaign and its candidate creators."""
    repo = MatchRepository(db)
    facts = EligibilityService(db)
    campaign = facts.campaign_facts_many([camp])[camp.id]
    return {
        "context": repo.campaign_context([camp.id]),
        "creators": repo.creators(creator_ids),
        "eligibility": facts.creator_facts(campaign),  # preferences, rates, availability, R8, R9
        "bundles": repo.active_bundles_for(creator_ids),
        "accounts": repo.verified_accounts_for(creator_ids, now=NOW),
        "deals": repo.signed_deals_for(creator_ids, since=date(2025, 11, 25)),
        "negotiations": repo.negotiations_for(creator_ids),
        "creator_vectors": repo.creator_representations(creator_ids),
        "campaign_vectors": repo.campaign_representations([camp.id]),
        "clusters": repo.current_clusters_for(creator_ids),
    }


def queries_for(creators: int) -> tuple[int, dict]:
    engine = make_engine()
    statements: list[str] = []
    with sessionmaker(autocommit=False, autoflush=False, bind=engine)() as db:
        camp, people = world(db, creators)
        enrich(db, camp, people)
        ids = [p.id for p in people]
        db.expire_all()
        camp = db.get(type(camp), camp.id)
        event.listen(engine, "before_cursor_execute",
                     lambda _c, _cur, statement, *_: statements.append(statement))
        loaded = load_everything(db, camp, ids)
        shape = {name: len(value) for name, value in loaded.items()}
        # Touch what the engine reads: nothing here may lazy-load.
        for person in loaded["creators"].values():
            assert person.content_analysis["output01"]["completed_posts"] == 12
        for facts in loaded["accounts"].values():
            assert all(f.snapshot is not None for f in facts)
    engine.dispose()
    return len(statements), shape


def test_the_loaders_issue_a_constant_number_of_queries():
    few, shape_few = queries_for(3)
    many, shape_many = queries_for(30)
    # 10 in MatchRepository + 7 in the loaders the eligibility rules already had.
    assert few == many == 17, (few, many)
    assert shape_few["creators"] == 3 and shape_many["creators"] == 30
    assert shape_many["clusters"] == shape_many["bundles"] == shape_many["accounts"] == 30


def test_the_loaders_return_the_right_rows(db):
    camp, people = world(db)
    product = enrich(db, camp, people)
    ids = [p.id for p in people]
    loaded = load_everything(db, camp, ids)
    first = ids[0]

    context = loaded["context"][camp.id]
    assert context.campaign.id == camp.id and context.brand.id == camp.brand_profile_id
    assert context.requirements.campaign_id == camp.id
    assert context.product.id == product.id
    assert [p.name for p in context.products] == ["Ragi chips"]  # the retired one is left out

    assert [b.name for b in loaded["bundles"][first]] == ["Launch pack"]  # active only
    [account] = loaded["accounts"][first]  # the expired token is not a verified account
    assert account.account.platform == Platform.YOUTUBE
    assert account.snapshot.followers == 5000  # the newest snapshot, not the older one

    [deal] = loaded["deals"][first]
    assert deal.collaboration.ends_on == date(2026, 12, 15)
    assert MatchRepository(db).signed_deals_for(ids, since=date(2027, 1, 1)) == {}
    [talk] = loaded["negotiations"][first]  # the withdrawn and the accepted ones are left out
    assert talk.proposal.status == ProposalStatus.COUNTER_OFFER
    assert talk.brand_id == camp.brand_profile_id

    assert loaded["creator_vectors"][first].is_current
    assert loaded["campaign_vectors"][camp.id].campaign_id == camp.id
    assert [float(c.share) for c in loaded["clusters"][first]] == [0.6, 0.3]  # current, largest first
    assert loaded["clusters"][first][0].engagement == {"median_views": 1200}
    assert {f.creator_id for f in loaded["eligibility"]} == set(ids)

    repo = MatchRepository(db)
    for loader in (repo.campaign_context, repo.creators, repo.active_bundles_for,
                   repo.negotiations_for, repo.creator_representations,
                   repo.campaign_representations, repo.current_clusters_for):
        assert loader([]) == {}

