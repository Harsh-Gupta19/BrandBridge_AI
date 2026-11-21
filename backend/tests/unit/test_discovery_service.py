"""Discovery stages 3 to 6 on SQLite: features from stored rows, Sb / Sc / Sr, MMR when the
policy asks, match_scores + match_evidence persisted with the four version strings, and the
API that reads them back. The pgvector query is a fake (nearest-first by a fixed order).

    pytest tests/unit/test_discovery_service.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.deps import get_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import recommendations as rec_endpoints
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_discovery_policy import CampaignDiscoveryPolicy
from app.models.campaign_representation import CampaignRepresentation
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import CampaignStatus, DataProvenance, DiscoveryMode, InitiatedBy, Platform
from app.models.match_evidence import MatchEvidence
from app.models.match_score import MatchScore
from app.models.rate_card_item import RateCardItem
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.models.user import User
from app.repositories.representation_repo import RepresentationRepository
from app.services.discovery import DiscoveryError, DiscoveryService

TABLES = {
    "users", "user_roles", "creator_profiles", "creator_preferences", "rate_card_items",
    "creator_availability", "social_accounts", "social_metric_snapshots",
    "creator_content_items", "brand_profiles", "brand_products", "campaigns",
    "campaign_requirements", "campaign_discovery_policy", "campaign_competitor_policies",
    "competitor_registry", "eligibility_exclusions", "creator_representations",
    "campaign_representations", "brand_product_representations", "match_scores",
    "match_evidence", "model_versions", "collaborations", "proposals", "ai_execution_logs",
}  # fmt: skip

VECTOR = [1.0] + [0.0] * 383  # pgvector binds a list; SQLite stores its text form


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )

    tables = [t for name, t in Base.metadata.tables.items() if name in TABLES]
    Base.metadata.create_all(engine, tables=tables)
    yield sessionmaker(autocommit=False, autoflush=False, bind=engine)
    engine.dispose()


def _user(db: Session, email: str) -> User:
    row = User(email=email, hashed_password="x", is_active=True, status="ACTIVE")
    db.add(row)
    db.flush()
    return row


def _creator(db: Session, name: str, *, categories, languages, rate=7000, followers=50000,
             engagement="0.0450", min_rate=None, city="Pune") -> CreatorProfile:  # fmt: skip
    p = CreatorProfile(
        user_id=_user(db, f"{name.lower()}@example.com").id,  # login compares lower-case
        display_name=name,
        headline=f"{name} makes things",
        country_code="IN",
        city=city,
        languages=languages,
        categories=categories,
        content_formats=["INSTAGRAM_REEL"],
        content_topics=["millets"],
        is_discoverable=True,
        status="PUBLISHED",
        completeness_score=Decimal("0.9"),
        audience_summary={
            "top_age_band": "25-34",
            "source": "AUTHORIZED_API",
            "reach_band": "micro",
        },
    )
    db.add(p)
    db.flush()
    db.add(RateCardItem(creator_id=p.id, platform=Platform.INSTAGRAM, content_type="REEL",
                        rate_amount=Decimal(rate), currency="INR", active=True))  # fmt: skip
    db.add(CreatorPreference(creator_id=p.id, preferred_models=["PAID"], accepted_categories=["food"],
                             min_rate_inr=Decimal(min_rate) if min_rate else None,
                             values_statement="honest reviews only"))  # fmt: skip
    account = SocialAccount(profile_id=p.id, profile_kind=InitiatedBy.CREATOR, platform=Platform.INSTAGRAM,
                            external_account_id=f"ig-{name}", handle=name, verified_by_oauth=True,
                            data_provenance=DataProvenance.AUTHORIZED_API)  # fmt: skip
    db.add(account)
    db.flush()
    db.add(SocialMetricSnapshot(social_account_id=account.id, captured_at=datetime.now(UTC) - timedelta(days=2),
                                followers=followers, engagement_rate=Decimal(engagement), average_views=1000,
                                median_views=800, posts_last_30_days=10,
                                data_provenance=DataProvenance.AUTHORIZED_API))  # fmt: skip
    db.add(CreatorRepresentation(creator_id=p.id, representation_version="multilingual-e5-small/src-v2",
                                 encoder_name="e5", source_text="x", overall_embedding=VECTOR, is_current=True))  # fmt: skip
    db.flush()
    return p


def _campaign(db: Session, brand_user: User, *, rerank: bool = False) -> Campaign:
    brand = BrandProfile(user_id=brand_user.id, brand_name="Aurum Foods", country_code="IN")
    db.add(brand)
    db.flush()
    c = Campaign(brand_profile_id=brand.id, title="Ragi chips launch", status=CampaignStatus.PUBLISHED,
                 currency="INR", objective="LAUNCH", budget_max=Decimal("300000"),
                 target_audience={"age_min": 18, "age_max": 35, "interests": ["millets"]})  # fmt: skip
    db.add(c)
    db.flush()
    db.add(CampaignRequirement(campaign_id=c.id, category="food", preferred_categories=["lifestyle"],
                               geographies=["IN-MH"], languages=["hi"], platforms=["INSTAGRAM"],
                               content_types=["INSTAGRAM_REEL"], max_rate_inr=Decimal("18000"),
                               confirmed_at=datetime.now(UTC)))  # fmt: skip
    db.add(CampaignDiscoveryPolicy(campaign_id=c.id, mode=DiscoveryMode.CONVENTIONAL, vertical_experience="ANY",
                                   novelty_weight=Decimal("0.2"), min_transferable_fit=Decimal("0.5"),
                                   enable_fairness_rerank=rerank, diversity_lambda=Decimal("0.3")))  # fmt: skip
    db.add(CampaignRepresentation(campaign_id=c.id, representation_version="multilingual-e5-small/camp-r1",
                                  encoder_name="e5", encoder_revision="test", recipe_version="camp-r1",
                                  embedding_role="query", source_text="[BRAND] ragi chips", source_hash="h",
                                  embedding=VECTOR, text_source="PRODUCT", is_current=True))  # fmt: skip
    db.flush()
    return c


@pytest.fixture()
def world(session_factory, monkeypatch):
    """Three creators; the fake index returns them nearest-first in a fixed order."""
    with session_factory() as db:
        brand_user = _user(db, "aarav@aurumfoods.in")
        campaign = _campaign(db, brand_user)
        priya = _creator(db, "Priya", categories=["food", "lifestyle"], languages=["hi", "mr"])
        rohan = _creator(
            db, "Rohan", categories=["fitness"], languages=["hi"], rate=200000
        )  # R5 FAIL
        meera = _creator(
            db, "Meera", categories=["food"], languages=["mr"], rate=6000
        )  # R4 FAIL (mr only)
        tara = _creator(
            db, "Tara", categories=["food"], languages=["hi"], rate=19000
        )  # R5 REVIEW (stretch)
        db.commit()
        ids = {"campaign": campaign.id, "priya": priya.id, "rohan": rohan.id, "meera": meera.id,
               "tara": tara.id, "brand_user": brand_user.id}  # fmt: skip
    order = [ids["rohan"], ids["priya"], ids["tara"], ids["meera"]]

    def nearest(self, vector, *, limit, exclude_ids, ef_search):
        # Every fixture vector is the same unit vector, so the true cosine is 1.0 for
        # all; Direction B computes the same dot product (the both-directions test).
        excluded = set(exclude_ids)
        rows = [(cid, 1.0, "multilingual-e5-small/src-v2") for cid in order if cid not in excluded]
        return rows[:limit]

    monkeypatch.setattr(RepresentationRepository, "nearest_creators", nearest)
    return ids


def test_generate_persists_scores_and_evidence_with_four_versions(session_factory, world):
    with session_factory() as db:
        out = DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
        rows = db.execute(select(MatchScore).order_by(MatchScore.final_rank)).scalars().all()
        exclusions = db.execute(select(EligibilityExclusion)).scalars().all()
        evidence = db.execute(select(MatchEvidence)).scalars().all()

    # Rohan (too expensive) and Meera (Marathi only) are excluded; Priya and Tara are scored.
    assert {r.creator_id for r in rows} == {world["priya"], world["tara"]}
    assert {e.creator_id for e in exclusions} >= {world["rohan"], world["meera"]}
    by_creator = {r.creator_id: r for r in rows}
    priya, tara = by_creator[world["priya"]], by_creator[world["tara"]]
    assert priya.final_rank == 1 and tara.final_rank == 2
    assert (
        tara.eligibility_status.value == "REVIEW_REQUIRED"
        and priya.eligibility_status.value == "PASS"
    )
    for r in rows:
        assert r.feature_version == "feat-v1" and r.model_version == "rules-v1"
        assert r.representation_version == "multilingual-e5-small/src-v2"
        assert r.campaign_representation_version == "multilingual-e5-small/camp-r1"
        assert r.scoring_profile == "NICHE_CREDIBILITY" and r.direction == "BRAND_TO_CREATOR"
        assert 0 < float(r.reciprocal_score) <= 1 and r.reranked_score is None
        assert r.components["pool"] == "same_vertical" and "category_overlap" in r.components
    # The REVIEW pair paid the 0.10 safety penalty and carries WARNING evidence.
    assert tara.components["sb_penalty"] == 0.1 and priya.components["sb_penalty"] == 0.0
    kinds = {(e.match_score_id, e.kind) for e in evidence}
    assert (tara.id, "WARNING") in kinds and (priya.id, "SEMANTIC") in kinds
    assert (priya.id, "WARNING") not in kinds

    # The response is built from the rows.
    assert out.pipeline.scored == 2 and out.pipeline.returned == 2
    assert out.pipeline.excluded == 2 and out.pipeline.review_required == 1
    assert out.pipeline.feature_version == "feat-v1" and out.pipeline.model_version == "rules-v1"
    assert out.pipeline.campaign_representation_version == "multilingual-e5-small/camp-r1"
    assert out.pipeline.text_source == "PRODUCT" and out.pipeline.rerank_applied is False
    first = out.items[0]
    assert first.creator.display_name == "Priya" and first.creator.followers == 50000
    assert first.scores.reciprocal == float(priya.reciprocal_score)
    assert any(e.kind == "SEMANTIC" for e in first.evidence)

    # A second run replaces the rows rather than piling up.
    with session_factory() as db:
        DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
        assert len(db.execute(select(MatchScore)).scalars().all()) == 2


def test_rerank_writes_reranked_scores_when_the_policy_asks(session_factory, world):
    with session_factory() as db:
        policy = db.get(CampaignDiscoveryPolicy, world["campaign"])
        policy.enable_fairness_rerank = True
        db.commit()
    with session_factory() as db:
        out = DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
    assert out.pipeline.rerank_applied is True
    assert all(item.scores.reranked is not None for item in out.items)
    assert [item.rank for item in out.items] == [1, 2]


def test_generate_refuses_without_a_vector_or_confirmation(session_factory, world):
    with session_factory() as db:
        db.query(CampaignRepresentation).delete()
        db.commit()
        with pytest.raises(DiscoveryError, match="no vector yet"):
            DiscoveryService(db).generate_for_campaign(world["campaign"])


def test_recommendations_api(session_factory, world, monkeypatch):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api = FastAPI()
    api.include_router(auth_endpoints.router, prefix="/api/v1")
    api.include_router(rec_endpoints.router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    client = TestClient(api)

    # The brand user needs a login: register a fresh brand account that owns nothing...
    other = client.post("/api/v1/auth/register", json={
        "email": "rival@nourishbites.in", "password": "millet2026", "accepted_terms": True,
        "roles": ["BRAND"], "brand_profile": {"brand_name": "Nourish Bites"}})  # fmt: skip
    assert other.status_code == 201, other.text
    headers = {"Authorization": f"Bearer {other.json()['tokens']['access_token']}"}
    campaign_id = world["campaign"]
    forbidden = client.post(
        f"/api/v1/campaigns/{campaign_id}/recommendations/generate", headers=headers
    )
    assert forbidden.status_code == 403
    missing = client.get(f"/api/v1/campaigns/{uuid4()}/recommendations", headers=headers)
    assert missing.status_code == 404

    # ...and the owning brand sees the ranking end to end.
    with session_factory() as db:
        from app.core.security import hash_password
        from app.models.enums import UserRole
        from app.models.user_role import UserRoleRow

        owner = db.get(User, world["brand_user"])
        owner.hashed_password = hash_password("millet2026")
        db.add(UserRoleRow(user_id=owner.id, role=UserRole.BRAND))
        db.commit()
    login = client.post(
        "/api/v1/auth/login", json={"email": "aarav@aurumfoods.in", "password": "millet2026"}
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['tokens']['access_token']}"}
    generated = client.post(
        f"/api/v1/campaigns/{campaign_id}/recommendations/generate?top_k=1", headers=headers
    )
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["pipeline"]["returned"] == 1 and body["pipeline"]["scored"] == 2
    assert body["items"][0]["creator"]["display_name"] == "Priya"
    left_out = client.get(f"/api/v1/campaigns/{campaign_id}/exclusions", headers=headers).json()
    assert left_out["excluded"] == 2 and left_out["review"] == 1
    assert set(left_out["counts"]) >= {"BUDGET", "LANGUAGE"}
    assert {i["display_name"] for i in left_out["items"] if not i["review"]} == {"Rohan", "Meera"}
    stored = client.get(f"/api/v1/campaigns/{campaign_id}/recommendations", headers=headers).json()
    assert stored["pipeline"]["scored"] == 2 and len(stored["items"]) == 2
    assert stored["items"][0]["scores"]["reciprocal"] == body["items"][0]["scores"]["reciprocal"]


def test_direction_b_feed_matches_direction_a_for_the_same_pair(session_factory, world):
    with session_factory() as db:
        a = DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
        b = DiscoveryService(db).refresh_for_creator(world["priya"], top_k=10)
        rows = db.execute(select(MatchScore)).scalars().all()
    assert b.pipeline.published == 1 and b.pipeline.returned == 1 and b.pipeline.blocked == 0
    item = b.items[0]
    assert item.campaign.title == "Ragi chips launch"
    assert item.campaign.brand_name == "Aurum Foods"
    assert item.eligibility_status == "PASS" and item.why  # plain reasons for the creator
    priya_a = next(i for i in a.items if i.creator.display_name == "Priya")
    # Same pair, same semantic score, same versions, same reciprocal score from both sides.
    assert item.scores.semantic == priya_a.scores.semantic == 1.0
    assert item.scores.reciprocal == priya_a.scores.reciprocal
    assert {r.direction for r in rows} == {"BRAND_TO_CREATOR", "CREATOR_TO_BRAND"}
    b_row = next(r for r in rows if r.direction == "CREATOR_TO_BRAND")
    assert b_row.campaign_representation_version == "multilingual-e5-small/camp-r1"
    assert b_row.representation_version == "multilingual-e5-small/src-v2"
    # Rohan fails the budget rule from his side too: his feed is empty, nothing stored.
    with session_factory() as db:
        empty = DiscoveryService(db).refresh_for_creator(world["rohan"], top_k=10)
    assert empty.pipeline.blocked == 1 and empty.items == []
    # B11: the same rules say why; Rohan is left out by the budget rule, Priya by nothing.
    with session_factory() as db:
        rohan = DiscoveryService(db).left_out(world["rohan"])
        priya = DiscoveryService(db).left_out(world["priya"])
    assert rohan.published == 1 and rohan.eligible == 0 and rohan.by_rule == {"BUDGET": 1}
    assert priya.eligible == 1 and priya.by_rule == {} and priya.paused is False
    # A paused creator sees nothing.
    with session_factory() as db:
        prefs = db.get(CreatorPreference, world["priya"])
        prefs.is_paused = True
        db.commit()
        paused = DiscoveryService(db).refresh_for_creator(world["priya"], top_k=10)
    assert paused.items == [] and paused.pipeline.blocked == 1


def test_opportunities_api(session_factory, world):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api = FastAPI()
    api.include_router(auth_endpoints.router, prefix="/api/v1")
    api.include_router(rec_endpoints.router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    client = TestClient(api)
    with session_factory() as db:
        from app.core.security import hash_password
        from app.models.enums import UserRole
        from app.models.user_role import UserRoleRow

        priya = db.get(CreatorProfile, world["priya"])
        owner = db.get(User, priya.user_id)
        owner.hashed_password = hash_password("millet2026")
        db.add(UserRoleRow(user_id=owner.id, role=UserRole.CREATOR))
        db.commit()
        email = owner.email
    login = client.post("/api/v1/auth/login", json={"email": email, "password": "millet2026"})
    headers = {"Authorization": f"Bearer {login.json()['tokens']['access_token']}"}
    first = client.get("/api/v1/creators/me/opportunity-feed", headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["pipeline"]["returned"] == 1  # computed on first open
    again = client.post("/api/v1/creators/me/opportunities/refresh?top_k=5", headers=headers)
    assert again.status_code == 200
    assert again.json()["items"][0]["campaign"]["title"] == "Ragi chips launch"


def test_feed_routes_do_not_collide_with_search_routes():
    """Search is registered first: a shared method + path would hide the discovery handler."""
    from app.api.v1.endpoints import search as search_endpoints

    def keys(router):
        return {(m, r.path) for r in router.routes for m in r.methods}

    assert keys(rec_endpoints.router) & keys(search_endpoints.router) == set()


# ---- F9: grounded explanations ---------------------------------------------------------------


class _Provider:
    """A fake provider that answers with the text it is given."""

    name = "fake"
    model = "fake-1"

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[tuple[str, str]] = []

    def complete(self, system, user, *, max_tokens=400):
        from app.ai.llm.provider import LLMResult

        self.calls.append((system, user))
        return LLMResult(self.text, self.name, self.model, 120, 40, 15)


def test_explanations_are_checked_logged_and_fall_back(session_factory, world):
    from app.models.ai_execution_log import AIExecutionLog
    from app.services.explanation import ExplanationService

    with session_factory() as db:
        DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
        row = next(
            r
            for r in db.execute(select(MatchScore)).scalars()
            if r.creator_id == world["priya"] and r.direction == "BRAND_TO_CREATOR"
        )
        semantic = float(row.semantic_score)

        # 1. A faithful answer: numbers from the packet only -> GENERATED.
        good = _Provider(
            f"Priya fits on category with content similarity {semantic:.2f}. "
            "Reach is 50,000 followers."
        )
        first = ExplanationService(db, good).explain(row, audience="BRAND")
        assert first.status == "GENERATED" and first.provider == "fake"
        assert first.unsupported_numbers == [] and "FACTS" in good.calls[0][1]
        assert (row.components or {})["explanation"]["status"] == "GENERATED"

        # 2. Read back, not regenerated.
        again = ExplanationService(db, _Provider("ignored")).explain(row, audience="BRAND")
        assert again.text == first.text and again.status == "GENERATED"

        # 3. An invented number -> FALLBACK with the deterministic text; the log says why.
        liar = _Provider("Priya has 2,000,000 followers and 93% engagement.")
        third = ExplanationService(db, liar).explain(row, audience="BRAND", force=True)
        assert third.status == "FALLBACK" and third.unsupported_numbers
        assert "Priya" in third.text and f"{semantic:.2f}" in third.text
        logs = (
            db.execute(select(AIExecutionLog).order_by(AIExecutionLog.created_at)).scalars().all()
        )
        assert [log.status for log in logs] == ["GENERATED", "FALLBACK"]
        assert logs[-1].error_category == "unsupported_number"
        assert logs[0].input_tokens == 120 and logs[0].prompt_version == "explain-v1"

        # 4. No provider at all -> FALLBACK, never an error.
        none = ExplanationService(db, None, use_configured=False).explain(
            row, audience="BRAND", force=True
        )
        assert none.status == "FALLBACK" and none.provider is None


def test_explanation_api_both_sides(session_factory, world, monkeypatch):
    import app.services.explanation as explanation_module

    monkeypatch.setattr(explanation_module, "get_provider", lambda: None)

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api = FastAPI()
    api.include_router(auth_endpoints.router, prefix="/api/v1")
    api.include_router(rec_endpoints.router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    client = TestClient(api)
    with session_factory() as db:
        from app.core.security import hash_password
        from app.models.enums import UserRole
        from app.models.user_role import UserRoleRow

        owner = db.get(User, world["brand_user"])
        owner.hashed_password = hash_password("millet2026")
        db.add(UserRoleRow(user_id=owner.id, role=UserRole.BRAND))
        priya = db.get(CreatorProfile, world["priya"])
        creator_user = db.get(User, priya.user_id)
        creator_user.hashed_password = hash_password("millet2026")
        db.add(UserRoleRow(user_id=creator_user.id, role=UserRole.CREATOR))
        db.commit()
        creator_email = creator_user.email
    brand = client.post(
        "/api/v1/auth/login", json={"email": "aarav@aurumfoods.in", "password": "millet2026"}
    ).json()
    bh = {"Authorization": f"Bearer {brand['tokens']['access_token']}"}
    campaign_id = world["campaign"]
    url = f"/api/v1/campaigns/{campaign_id}/recommendations/{world['priya']}/explanation"
    assert client.get(url, headers=bh).status_code == 409  # before discovery
    client.post(f"/api/v1/campaigns/{campaign_id}/recommendations/generate", headers=bh)
    got = client.get(url, headers=bh)
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["status"] == "FALLBACK" and "Priya" in body["text"] and body["facts"]["facts"]
    # the creator's side
    creator = client.post(
        "/api/v1/auth/login", json={"email": creator_email, "password": "millet2026"}
    ).json()
    ch = {"Authorization": f"Bearer {creator['tokens']['access_token']}"}
    client.get("/api/v1/creators/me/opportunity-feed", headers=ch)
    mine = client.get(f"/api/v1/creators/me/opportunities/{campaign_id}/explanation", headers=ch)
    assert mine.status_code == 200, mine.text
    assert mine.json()["audience"] == "CREATOR" and "feed" in mine.json()["text"]
