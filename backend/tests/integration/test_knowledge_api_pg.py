"""POST /knowledge/ask on PostgreSQL with a fake LLM and a fake encoder: who may ask about what,
visibility of campaign / product ids (404, no existence leak), snippets from visible chunks,
marketplace routes, the busy slot and the daily model-call cap, and per-user 429s.

Set TEST_DATABASE_URL to run; each test migrates its own schema to head and rolls back.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.ai.prompts.knowledge_answer_v1 import AnswerOutput
from app.ai.routing import Route
from app.api.deps import get_current_user
from app.api.v1.endpoints import knowledge as endpoint
from app.core.config import settings
from app.models.document import Document
from app.models.enums import UserRole
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.services import knowledge_api
from app.services.knowledge import READY, KnowledgeService
from app.services.knowledge_answer import TTLCache
from app.services.knowledge_api import KnowledgeApiService
from app.services.knowledge_limits import LLMGate
from tests.integration import test_content_intelligence_cli_pg as base
from tests.support.rag_pdf import make_pdf
from tests.unit.test_knowledge_answer import FakeLLM
from tests.unit.test_knowledge_service import FakeEncoder

engine = base.engine
db = base.db

ASK = "/api/v1/knowledge/ask"
FORBIDDEN_KEYS = {"chunk_id", "score", "vector_score", "fused_score", "keyword_rank",
                  "vector_rank", "details", "violations", "error_category", "model",
                  "embedding", "text"}


class QueryEncoder(FakeEncoder):
    def query(self, text: str):
        return self.passages([text])[0]


class SteadyLLM(FakeLLM):
    """Always answers "See the overview." citing c1 (grounded: no numbers)."""

    def __init__(self):
        super().__init__()

    def with_structured_output(self, schema, *, method, include_raw):
        self.outputs = [AnswerOutput(status="ANSWERED", answer="See the overview.",
                                     citations=["c1"], language="en")]
        return super().with_structured_output(schema, method=method, include_raw=include_raw)


def _user(db, role: UserRole) -> User:
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(user)
    db.flush()
    db.add(UserRoleRow(id=uuid4(), user_id=user.id, role=role))
    db.flush()
    db.refresh(user)
    return user


def _sheet(db, tmp_path, brand_id, user_id, title, *, visibility, product_id):
    path = tmp_path / f"{uuid4()}.pdf"
    path.write_bytes(make_pdf([["Overview", *(f"The {title} keeps well in humid weather and "
                                              f"travels well on long commutes, sentence {i}."
                                              for i in range(4))]]))
    document = Document(
        id=uuid4(), owner_type="BRAND", owner_id=brand_id, brand_profile_id=brand_id,
        product_id=product_id, document_type="PRODUCT_SHEET" if product_id else "GUIDELINE",
        visibility=visibility, title=title, filename=path.name, storage_uri=path.as_uri(),
        mime_type="application/pdf", checksum=uuid4().hex, uploaded_by=user_id,
        ingest_status="PENDING")
    service = KnowledgeService(db, FakeEncoder())
    service.register([document])
    assert service.ingest(document.id).status == READY
    return document.id


@pytest.fixture()
def world(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", True)
    # SteadyLLM answers in v1's shape and the quotes are tuned for the f61 extractive (run 3,
    # b8a2c93, made v2 / run3 the defaults; those are tested in tests/unit/test_knowledge_*).
    monkeypatch.setattr(settings, "rag_answer_prompt", "v1")
    monkeypatch.setattr(settings, "rag_extractive", "f61")
    monkeypatch.setattr(settings, "rag_user_per_minute", 100)
    monkeypatch.setattr(settings, "rag_user_per_day", 1000)
    knowledge_api.reset_limits()
    w = {}
    for name in ("a", "b"):
        user = _user(db, UserRole.BRAND)
        brand = uuid4()
        db.execute(sa.text("INSERT INTO brand_profiles (id, user_id, brand_name) "
                           "VALUES (:i, :u, :n)"),
                   {"i": brand, "u": user.id, "n": f"Brand {name} {uuid4().hex[:6]}"})
        product = uuid4()
        db.execute(sa.text("INSERT INTO brand_products (id, brand_id, name) VALUES (:i, :b, :n)"),
                   {"i": product, "b": brand, "n": f"Millet bar {name}"})
        campaign = uuid4()
        db.execute(sa.text("INSERT INTO campaigns (id, brand_profile_id, title, product_id) "
                           "VALUES (:i, :b, 'Launch', :p)"), {"i": campaign, "b": brand, "p": product})
        w[name] = dict(user=user, brand=brand, product=product, campaign=campaign,
                       sheet=_sheet(db, tmp_path, brand, user.id, f"Millet bar {name}",
                                    visibility="SHARED_WITH_CREATORS", product_id=product),
                       internal=_sheet(db, tmp_path, brand, user.id, f"Guide {name}",
                                       visibility="INTERNAL", product_id=None))
    for name, linked in (("creator", True), ("loner", False)):
        user = _user(db, UserRole.CREATOR)
        creator = uuid4()
        db.execute(sa.text("INSERT INTO creator_profiles (id, user_id, display_name) "
                           "VALUES (:i, :u, 'Priya')"), {"i": creator, "u": user.id})
        if linked:
            db.execute(sa.text("INSERT INTO proposals (id, campaign_id, creator_profile_id, "
                               "status, initiated_by) VALUES (:i, :c, :cr, 'SUBMITTED', "
                               "'CREATOR')"),
                       {"i": uuid4(), "c": w["a"]["campaign"], "cr": creator})
        w[name] = dict(user=user, creator=creator)
    db.flush()

    llm = SteadyLLM()
    app = FastAPI()
    app.include_router(endpoint.router, prefix="/api/v1")
    current = {"user": w["a"]["user"]}
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    app.dependency_overrides[endpoint.get_knowledge_service] = lambda: KnowledgeApiService(
        db, chat_model=llm, encoder=QueryEncoder())
    monkeypatch.setattr("app.services.knowledge_answer.default_cache", lambda: TTLCache(60))
    # Ask text is always real data; these tests cover the answer path, not the ZDR route
    # (tests/unit/test_knowledge_ask_routing.py), so the route is the one ZDR allows.
    monkeypatch.setattr(knowledge_api, "ask_route", lambda: Route("fallback", "real_data_zdr"))
    w.update(client=TestClient(app), as_user=lambda who: current.update(user=w[who]["user"]),
             llm=llm)
    yield w
    knowledge_api.reset_limits()


def _ask(w, who, **body):
    w["as_user"](who)
    body.setdefault("question", "Does the millet bar keep well in humid weather?")
    return w["client"].post(ASK, json={k: str(v) if isinstance(v, UUID) else v
                                       for k, v in body.items()})


def _documents(response) -> set[str]:
    return {c["document_id"] for c in response.json()["citations"]}


def _no_internals(payload) -> None:
    def walk(node):
        if isinstance(node, dict):
            assert not FORBIDDEN_KEYS & set(node), FORBIDDEN_KEYS & set(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(payload)


def test_brand_answers_only_from_its_own_documents(world):
    response = _ask(world, "a")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ANSWERED" and body["fallback"] == "none"
    assert _documents(response) <= {str(world["a"]["sheet"]), str(world["a"]["internal"])}
    assert all(0 < len(c["snippet"]) <= 200 for c in body["citations"])
    _no_internals(body)
    response_b = _ask(world, "b")
    assert _documents(response_b) <= {str(world["b"]["sheet"]), str(world["b"]["internal"])}


def test_another_brands_campaign_or_product_is_404(world):
    assert _ask(world, "b", campaign_id=world["a"]["campaign"]).status_code == 404
    assert _ask(world, "b", product_id=world["a"]["product"]).status_code == 404
    assert _ask(world, "b", campaign_id=uuid4()).status_code == 404  # same as missing


def test_linked_creator_gets_the_shared_sheet_never_internal(world):
    response = _ask(world, "creator", campaign_id=world["a"]["campaign"])
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ANSWERED"
    assert _documents(response) == {str(world["a"]["sheet"])}
    other = _ask(world, "creator", campaign_id=world["b"]["campaign"])
    assert other.status_code == 404  # not linked: no existence leak


def test_unlinked_creator_is_not_covered_without_a_model_call(world):
    calls_before = len(world["llm"].calls)
    response = _ask(world, "loner")
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["citations"]) == ("NOT_COVERED", [])
    assert len(world["llm"].calls) == calls_before


def test_marketplace_routes_return_the_target(world):
    body = _ask(world, "a", question="Find me creators for my launch").json()
    assert (body["status"], body["route"], body["target"]) == ("OUT_OF_SCOPE", "SEARCH", "search")
    body = _ask(world, "creator", question="Find me some paid campaigns").json()
    assert (body["route"], body["target"]) == ("OPPORTUNITIES", "opportunities")


def test_busy_slot_and_daily_cap_fall_back_to_extractive(world):
    gate = LLMGate(1, 100, wait_seconds=0.05)
    knowledge_api._gate = gate
    assert gate.acquire() is None  # someone else holds the only slot
    busy = _ask(world, "a", question="Does the millet bar travel well on commutes?").json()
    gate.release()
    assert busy["fallback"] == "extractive" and busy["citations"]
    knowledge_api._gate = LLMGate(4, 0)
    capped = _ask(world, "a", question="Is the millet bar fine in humid weather?").json()
    assert capped["fallback"] == "extractive" and capped["status"] == "ANSWERED"


def test_per_user_limits_are_429(world, monkeypatch):
    monkeypatch.setattr(settings, "rag_user_per_minute", 2)
    knowledge_api.reset_limits()
    assert _ask(world, "a").status_code == 200
    assert _ask(world, "a").status_code == 200
    third = _ask(world, "a")
    assert third.status_code == 429 and "minute" in third.json()["detail"]
    assert _ask(world, "b").status_code == 200  # per user
    monkeypatch.setattr(settings, "rag_user_per_minute", 100)
    monkeypatch.setattr(settings, "rag_user_per_day", 1)
    knowledge_api.reset_limits()
    assert _ask(world, "a").status_code == 200
    day = _ask(world, "a")
    assert day.status_code == 429 and "today" in day.json()["detail"]
