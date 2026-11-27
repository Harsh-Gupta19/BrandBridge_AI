"""B15a on PostgreSQL: GET /knowledge/campaigns(/{id}) against the real LINKED_CAMPAIGNS SQL.

Reuses the knowledge API world (two brands, each with a campaign, a shared product sheet and an
internal guide; a creator linked to brand a by a proposal; a creator with no link).
Set TEST_DATABASE_URL to run.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
import sqlalchemy as sa

from app.api.v1.endpoints import knowledge as endpoint
from app.core.config import settings
from app.database.session import get_db
from app.models.enums import UserRole
from app.repositories.chunk_search_repo import KnowledgeAccessRepository
from app.services.knowledge_campaigns import KnowledgeCampaignsService
from tests.integration import test_knowledge_api_pg as knowledge

engine = knowledge.engine
db = knowledge.db
world = knowledge.world

LIST = "/api/v1/knowledge/campaigns"


@pytest.fixture(autouse=True)
def use_test_session(world, db):
    """Every request in these tests uses the test session: the new routes' service and the
    app's get_db are both overridden, so nothing can reach the default engine (notes.md rule B)."""
    overrides = world["client"].app.dependency_overrides
    overrides[get_db] = lambda: db
    overrides[endpoint.get_knowledge_campaigns_service] = lambda: KnowledgeCampaignsService(db)
    yield
    overrides.pop(get_db, None)
    overrides.pop(endpoint.get_knowledge_campaigns_service, None)


def _score(db, campaign, creator, status, score=0.72):
    db.execute(sa.text(
        "INSERT INTO match_scores (id, campaign_id, creator_id, direction, eligibility_status, "
        "reciprocal_score, feature_version, model_version, scoring_profile) "
        "VALUES (:i, :c, :cr, 'BRAND_TO_CREATOR', :s, :r, 'f1', 'm1', 'p1')"),
        {"i": uuid4(), "c": campaign, "cr": creator, "s": status, "r": score})


def _campaign(db, brand, product, title):
    campaign = uuid4()
    db.execute(sa.text("INSERT INTO campaigns (id, brand_profile_id, title, product_id) "
                       "VALUES (:i, :b, :t, :p)"), {"i": campaign, "b": brand, "t": title, "p": product})
    return campaign


def _as(world, who):
    world["as_user"](who)
    return world["client"]


def test_listed_campaigns_are_exactly_the_askable_ones(world, db):
    creator = world["creator"]["creator"]
    # Brand b: matched (PASS). Brand b, second campaign: Review only (not askable).
    _score(db, world["b"]["campaign"], creator, "PASS", 0.81)
    review = _campaign(db, world["b"]["brand"], world["b"]["product"], "Review campaign")
    _score(db, review, creator, "REVIEW_REQUIRED", 0.66)
    db.flush()
    body = _as(world, "creator").get(LIST).json()
    by_id = {i["campaign_id"]: i for i in body["items"]}
    askable = {i for i, item in by_id.items() if item["askable"]}
    accepted = {str(c) for c in KnowledgeAccessRepository(db).linked_campaign_ids(creator)}
    assert askable == accepted == {str(world["a"]["campaign"]), str(world["b"]["campaign"])}
    assert body["total"] == 3
    a, b, r = by_id[str(world["a"]["campaign"])], by_id[str(world["b"]["campaign"])], by_id[str(review)]
    assert (a["link"], b["link"], r["link"]) == ("proposal", "match", "review")
    assert (b["match_pct"], r["match_pct"]) == (81, 66) and r["askable"] is False
    # Groups in B15a order: Applied, then Matched, then Review.
    assert [i["link"] for i in body["items"]] == ["proposal", "match", "review"]
    # And the ask path agrees: the Review campaign is refused, the matched one answered.
    client = _as(world, "creator")
    question = "Does the millet bar keep well in humid weather?"
    assert client.post("/api/v1/knowledge/ask",
                       json={"question": question, "campaign_id": str(review)}).status_code == 404
    assert client.post("/api/v1/knowledge/ask",
                       json={"question": question,
                             "campaign_id": str(world["b"]["campaign"])}).status_code == 200


def test_document_counts_only_shared_documents_by_status(world, db):
    creator = world["creator"]["creator"]
    brand, product = world["a"]["brand"], world["a"]["product"]
    user = world["a"]["user"].id
    for status in ("PENDING", "PROCESSING", "FAILED"):
        db.execute(sa.text(
            "INSERT INTO documents (id, owner_type, owner_id, brand_profile_id, product_id, "
            "document_type, visibility, title, filename, storage_uri, uploaded_by, ingest_status) "
            "VALUES (:i, 'BRAND', :b, :b, :p, 'GUIDELINE', 'SHARED_WITH_CREATORS', :t, 'f.pdf', "
            "'file:///x.pdf', :u, :s)"),
            {"i": uuid4(), "b": brand, "p": product, "t": f"Doc {status}", "u": user, "s": status})
    db.flush()
    item = _as(world, "creator").get(f"{LIST}/{world['a']['campaign']}").json()
    # The shared sheet is READY; the internal guide is never counted.
    assert item["documents"] == {"ready": 1, "reading": 2, "failed": 1}
    assert item["brand_name"].startswith("Brand a") and item["campaign_name"] == "Launch"
    assert creator  # linked through the fixture's proposal
    # B15 names the same four documents: READY first, then being read, then failed; the
    # internal guide is never listed.
    docs = item["shared_documents"]
    assert [d["status"] for d in docs] == ["ready", "reading", "reading", "failed"]
    assert all(not d["title"].startswith("Guide ") for d in docs)
    assert {d["title"] for d in docs[1:]} == {"Doc PENDING", "Doc PROCESSING", "Doc FAILED"}
    assert docs[0]["product_name"] and docs[0]["document_type"]
    assert all(d["sections"] == 0 for d in docs[1:])
    # The list keeps counts only.
    listed = _as(world, "creator").get(LIST).json()["items"]
    assert all(i["shared_documents"] == [] for i in listed)


def test_invitation_and_collaboration_links(world, db):
    creator = world["creator"]["creator"]
    invited = _campaign(db, world["b"]["brand"], world["b"]["product"], "Invited")
    db.execute(sa.text("INSERT INTO proposals (id, campaign_id, creator_profile_id, status, "
                       "initiated_by) VALUES (:i, :c, :cr, 'SUBMITTED', 'BRAND')"),
               {"i": uuid4(), "c": invited, "cr": creator})
    # A brand's draft invitation is not a link (LINKED_CAMPAIGNS leaves it out).
    draft = _campaign(db, world["b"]["brand"], world["b"]["product"], "Draft invite")
    db.execute(sa.text("INSERT INTO proposals (id, campaign_id, creator_profile_id, status, "
                       "initiated_by) VALUES (:i, :c, :cr, 'DRAFT', 'BRAND')"),
               {"i": uuid4(), "c": draft, "cr": creator})
    db.flush()
    body = _as(world, "creator").get(LIST, params={"brand_id": str(world["b"]["brand"])}).json()
    assert [(i["campaign_name"], i["link"]) for i in body["items"]] == [("Invited", "invitation")]


def test_refusals(world, db):
    # Not linked → 404 (no existence leak); the unlinked creator lists nothing.
    assert _as(world, "creator").get(f"{LIST}/{world['b']['campaign']}").status_code == 404
    assert _as(world, "creator").get(f"{LIST}/{uuid4()}").status_code == 404
    assert _as(world, "loner").get(LIST).json() == {"items": [], "total": 0}
    # Brands don't list campaigns to ask about.
    assert _as(world, "a").get(LIST).status_code == 403
    assert world["a"]["user"].has_role(UserRole.BRAND)


def test_rag_off_is_404(world, monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", False)
    assert _as(world, "creator").get(LIST).status_code == 404
