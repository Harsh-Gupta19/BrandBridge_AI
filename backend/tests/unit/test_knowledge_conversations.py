"""Saved Ask conversations (B4): the thread rules without a Postgres database.

Repository and service on in-memory SQLite (only ``users`` and ``rag_messages``); the endpoints
with a fake service. Postgres-only checks (migration up / down / up, real ask end to end) are in
tests/integration/test_knowledge_conversations_pg.py.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.deps import get_current_user
from app.api.v1.endpoints import knowledge as endpoint
from app.core.config import settings
from app.database.base import Base
from app.models.enums import UserRole
from app.models.rag_message import RagMessage
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.repositories.rag_conversation_repo import RagConversationRepository
from app.schemas.knowledge import KnowledgeAnswerOut, KnowledgeAskIn, KnowledgeCitationOut
from app.services import knowledge_api
from app.services.knowledge_api import KnowledgeApiService, KnowledgeNotFound
from app.services.knowledge_conversations import (
    FOLLOW_UP_MAX_WORDS,
    ConversationNotFound,
    KnowledgeConversationsService,
    follow_up_question,
)


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw) -> str:
    return "JSON"


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _fk(conn, _rec):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine, tables=[User.__table__, UserRoleRow.__table__, RagMessage.__table__])
    with Session(engine) as session:
        yield session
    engine.dispose()


def user(db) -> User:
    row = User(id=uuid4(), email=f"{uuid4()}@example.test", hashed_password="x")
    db.add(row)
    db.commit()
    return row


def answer(text="Paid in 15 days.", **kw) -> KnowledgeAnswerOut:
    data = dict(status="ANSWERED", answer=text, route=None, target=None, fallback="none",
                language="en", citations=[], cache_hit=False, prompt_version="v1", latency_ms=1)
    return KnowledgeAnswerOut(**{**data, **kw})


def ask(question="When do I get paid?", **kw) -> KnowledgeAskIn:
    return KnowledgeAskIn(question=question, **kw)


def sample_citation() -> KnowledgeCitationOut:
    return KnowledgeCitationOut(
        document_id=uuid4(), title="Sample guideline", section_title="Payment", page_from=None,
        page_to=None, snippet="You will be paid within 15 days.",
        source_kind="AI_SAMPLE_GUIDELINE")


# ---- follow_up_question -------------------------------------------------------------------


def test_a_new_thread_or_a_long_question_is_asked_as_typed():
    assert follow_up_question("And the payment?", []) == "And the payment?"
    long = " ".join(["word"] * (FOLLOW_UP_MAX_WORDS + 1))
    assert follow_up_question(long, ["What are the usage rights?"]) == long


def test_a_short_follow_up_carries_the_last_two_questions_only():
    got = follow_up_question("And for how long?", ["first", "What are usage rights?", "In ads?"])
    assert got == "What are usage rights? In ads? And for how long?"


def test_the_follow_up_fits_the_question_limit_cutting_the_oldest_first():
    old, new = "a" * 400, "b" * 150
    got = follow_up_question("and then?", [old, new])
    assert got == f"{new} and then?" and len(got) <= 500
    assert follow_up_question("and then?", ["c" * 600]) == "and then?"


# ---- the service --------------------------------------------------------------------------


def test_save_stores_the_answer_exactly_as_shown_with_label_and_source_kind(db):
    me = user(db)
    service = KnowledgeConversationsService(db)
    thread = service.open(me, UserRole.CREATOR, None)
    shown = answer(citations=[sample_citation()],
                   disclaimer="Based on a sample guideline written by BrandBridge AI. "
                              "Not issued by Acme.")
    cid = service.save(me, UserRole.CREATOR, thread, ask(), shown)
    history = service.history(me, UserRole.CREATOR, cid)
    [message] = history.messages
    assert history.title == "When do I get paid?"
    assert message.disclaimer == shown.disclaimer
    assert message.citations[0].source_kind == "AI_SAMPLE_GUIDELINE"
    assert message.answer == "Paid in 15 days." and message.status == "ANSWERED"


def test_a_thread_is_only_visible_to_its_user_and_role(db):
    me, other = user(db), user(db)
    service = KnowledgeConversationsService(db)
    cid = service.save(me, UserRole.BRAND, service.open(me, UserRole.BRAND, None), ask(), answer())
    for who, role in ((other, UserRole.BRAND), (me, UserRole.CREATOR)):
        with pytest.raises(ConversationNotFound):
            service.open(who, role, cid)
        with pytest.raises(ConversationNotFound):
            service.history(who, role, cid)
        with pytest.raises(ConversationNotFound):
            service.delete(who, role, cid)
        assert service.list(who, role, 50, 0).total == 0
    assert service.history(me, UserRole.BRAND, cid).messages  # still there


def test_a_follow_up_gets_the_last_two_questions_and_the_threads_campaign(db):
    me = user(db)
    service = KnowledgeConversationsService(db)
    campaign = uuid4()
    thread = service.open(me, UserRole.CREATOR, None)
    for q in ("Q1 usage rights?", "Q2 payment?", "Q3 exclusivity?"):
        service.save(me, UserRole.CREATOR, thread, ask(q, campaign_id=campaign), answer())
    again = service.open(me, UserRole.CREATOR, thread.conversation_id)
    assert again.previous_questions == ["Q2 payment?", "Q3 exclusivity?"]
    assert again.campaign_id == campaign


def test_list_is_newest_first_with_first_question_as_title_and_pages(db):
    me = user(db)
    repo, service = RagConversationRepository(db), KnowledgeConversationsService(db)
    base = datetime(2026, 12, 1, tzinfo=UTC)
    ids = [uuid4() for _ in range(3)]
    for n, cid in enumerate(ids):
        for m in range(n + 1):
            row = repo.add(conversation_id=cid, user_id=me.id, role="BRAND", campaign_id=None,
                           product_id=None, question=f"thread {n} question {m}", answer="a",
                           status="ANSWERED", citations=[], disclaimer=None)
            row.created_at = base + timedelta(days=n, minutes=m)
    db.commit()
    page = service.list(me, UserRole.BRAND, 2, 0)
    assert page.total == 3 and [i.conversation_id for i in page.items] == [ids[2], ids[1]]
    assert [i.title for i in page.items] == ["thread 2 question 0", "thread 1 question 0"]
    assert [i.message_count for i in page.items] == [3, 2]
    assert [i.campaign_id for i in page.items] == [None, None]
    assert [i.conversation_id for i in service.list(me, UserRole.BRAND, 2, 2).items] == [ids[0]]


def test_delete_removes_only_that_thread(db):
    me = user(db)
    service = KnowledgeConversationsService(db)
    one = service.save(me, UserRole.BRAND, service.open(me, UserRole.BRAND, None), ask(), answer())
    two = service.save(me, UserRole.BRAND, service.open(me, UserRole.BRAND, None), ask(), answer())
    service.delete(me, UserRole.BRAND, one)
    assert [i.conversation_id for i in service.list(me, UserRole.BRAND, 50, 0).items] == [two]


def test_deleting_the_user_deletes_the_threads(db):
    me = user(db)
    service = KnowledgeConversationsService(db)
    service.save(me, UserRole.BRAND, service.open(me, UserRole.BRAND, None), ask(), answer())
    db.execute(delete(User).where(User.id == me.id))  # the database cascades, not the ORM
    db.commit()
    assert db.query(RagMessage).count() == 0


# ---- inside KnowledgeApiService.ask --------------------------------------------------------


class FakeAnswerService:
    """Records the question it is asked and returns a fixed result."""

    def __init__(self):
        self.questions = []

    def answer(self, question, scope, product_id=None):
        self.questions.append(question)
        return SimpleNamespace(
            status="ANSWERED", answer=f"answer to: {question}", citations=[], route=None,
            fallback="none", language="en", cache_hit=False, prompt_version="v1",
            latency_ms={"total": 1}, stages_ms={})


def api(db, monkeypatch, *, enabled):
    monkeypatch.setattr(settings, "rag_conversations_enabled", enabled)
    monkeypatch.setattr(knowledge_api, "limiter",
                        lambda: SimpleNamespace(check=lambda _uid: None))
    fake = FakeAnswerService()
    service = KnowledgeApiService(db, answer_service=fake)
    service._scope = lambda _u, _r: SimpleNamespace(include_ai_samples=False)
    service._visible_product = lambda *_a: None
    service._pin_samples = lambda scope, _c: scope
    service._names = lambda _s: None
    service._public = lambda r: answer(r.answer)
    monkeypatch.setattr(knowledge_api, "ask_route", lambda: None)
    monkeypatch.setattr(knowledge_api, "fallback_info", lambda: None)
    return service, fake


def test_ask_with_the_flag_off_stores_nothing_and_ignores_conversation_id(db, monkeypatch):
    me = user(db)
    service, fake = api(db, monkeypatch, enabled=False)
    out = service.ask(me, UserRole.BRAND, ask("And the payment?", conversation_id=uuid4()))
    assert out.conversation_id is None
    assert fake.questions == ["And the payment?"]
    assert db.query(RagMessage).count() == 0


def test_ask_saves_the_thread_and_a_follow_up_is_answered_with_context(db, monkeypatch):
    me = user(db)
    service, fake = api(db, monkeypatch, enabled=True)
    first = service.ask(me, UserRole.BRAND, ask("What are the usage rights?"))
    second = service.ask(me, UserRole.BRAND,
                         ask("And for how long?", conversation_id=first.conversation_id))
    assert second.conversation_id == first.conversation_id
    assert fake.questions == ["What are the usage rights?",
                              "What are the usage rights? And for how long?"]
    stored = [m.question for m in KnowledgeConversationsService(db).history(
        me, UserRole.BRAND, first.conversation_id).messages]
    assert stored == ["What are the usage rights?", "And for how long?"]  # as typed


def test_someone_elses_conversation_id_is_not_found_and_nothing_is_asked(db, monkeypatch):
    me, other = user(db), user(db)
    service, fake = api(db, monkeypatch, enabled=True)
    theirs = service.ask(other, UserRole.BRAND, ask("Private question here?"))
    fake.questions.clear()
    with pytest.raises(KnowledgeNotFound):
        service.ask(me, UserRole.BRAND, ask("And?", conversation_id=theirs.conversation_id))
    assert fake.questions == []


def test_a_failed_answer_saves_nothing(db, monkeypatch):
    me = user(db)
    service, fake = api(db, monkeypatch, enabled=True)
    fake.answer = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        service.ask(me, UserRole.BRAND, ask())
    assert db.query(RagMessage).count() == 0


# ---- endpoints ------------------------------------------------------------------------------


class FakeConversations:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    def list(self, user, role, limit, offset):
        self.calls.append(("list", role, limit, offset))
        return {"items": [], "total": 0, "limit": limit, "offset": offset}

    def history(self, user, role, conversation_id):
        self.calls.append(("history", conversation_id))
        if self.error:
            raise self.error
        return {"conversation_id": str(conversation_id), "title": "t", "messages": []}

    def delete(self, user, role, conversation_id):
        self.calls.append(("delete", conversation_id))
        if self.error:
            raise self.error


def http(monkeypatch, service, *, rag=True, conversations=True, signed_in=True) -> TestClient:
    monkeypatch.setattr(settings, "rag_enabled", rag)
    monkeypatch.setattr(settings, "rag_conversations_enabled", conversations)
    app = FastAPI()
    app.include_router(endpoint.router, prefix="/api/v1")
    app.dependency_overrides[endpoint.get_conversations_service] = lambda: service
    if signed_in:
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=uuid4(), has_role=lambda role: role.value == "BRAND")
    return TestClient(app)


BASE = "/api/v1/knowledge/conversations"


def test_the_thread_endpoints_are_404_while_the_flag_is_off(monkeypatch):
    client = http(monkeypatch, FakeConversations(), conversations=False)
    one = f"{BASE}/{uuid4()}"
    assert client.get(BASE).status_code == 404
    assert client.get(one).status_code == 404
    assert client.delete(one).status_code == 404


def test_the_thread_endpoints_need_a_signed_in_brand_or_creator(monkeypatch):
    assert http(monkeypatch, FakeConversations(), signed_in=False).get(BASE).status_code == 401


def test_list_get_and_delete(monkeypatch):
    service = FakeConversations()
    client = http(monkeypatch, service)
    cid = uuid4()
    assert client.get(BASE, params={"limit": 5, "offset": 10}).json()["total"] == 0
    assert service.calls[0] == ("list", UserRole.BRAND, 5, 10)
    assert client.get(f"{BASE}/{cid}").status_code == 200
    assert client.delete(f"{BASE}/{cid}").status_code == 204


def test_someone_elses_thread_is_a_plain_404(monkeypatch):
    client = http(monkeypatch, FakeConversations(error=ConversationNotFound("x")))
    for response in (client.get(f"{BASE}/{uuid4()}"), client.delete(f"{BASE}/{uuid4()}")):
        assert response.status_code == 404 and response.json()["detail"] == "Not found."


def test_list_limits_are_validated(monkeypatch):
    client = http(monkeypatch, FakeConversations())
    assert client.get(BASE, params={"limit": 0}).status_code == 422
    assert client.get(BASE, params={"limit": 101}).status_code == 422
    assert client.get(BASE, params={"offset": -1}).status_code == 422
