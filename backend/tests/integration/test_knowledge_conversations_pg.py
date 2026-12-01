"""Saved Ask conversations (B4) on PostgreSQL with a fake LLM and encoder: a real ask is saved
and listed, follow-ups stay in their thread, another user's thread is a 404, a thread is deleted
with the user, and the retention script's Postgres path works.

Set TEST_DATABASE_URL to run; each test migrates its own schema to head and rolls back.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa

from app.api.v1.endpoints import knowledge as endpoint
from app.core.config import settings
from app.models.rag_message import RagMessage
from app.models.user import User
from app.services.knowledge_conversations import KnowledgeConversationsService
from scripts.ops import rag_conversations_retention as retention
from tests.integration import test_content_intelligence_cli_pg as base
from tests.integration import test_knowledge_api_pg as api

engine, db = base.engine, base.db  # fixtures
world, _ask = api.world, api._ask

BASE = "/api/v1/knowledge/conversations"
QUESTION = "Does the millet bar keep well in humid weather?"


@pytest.fixture(autouse=True)
def conversations_on(monkeypatch, world, db):
    monkeypatch.setattr(settings, "rag_conversations_enabled", True)
    # the thread endpoints use the test's session (the schema lives in its transaction)
    world["client"].app.dependency_overrides[endpoint.get_conversations_service] = (
        lambda: KnowledgeConversationsService(db))


def test_an_ask_is_saved_and_a_follow_up_joins_its_thread(world):
    first = _ask(world, "a")
    assert first.status_code == 200, first.text
    cid = first.json()["conversation_id"]
    second = _ask(world, "a", question="And on a long commute?", conversation_id=cid)
    assert second.json()["conversation_id"] == cid
    assert len(world["llm"].calls) >= 1

    world["as_user"]("a")
    listed = world["client"].get(BASE).json()
    assert listed["total"] == 1 and listed["items"][0]["title"] == QUESTION
    assert listed["items"][0]["message_count"] == 2 and listed["items"][0]["campaign_id"] is None
    history = world["client"].get(f"{BASE}/{cid}").json()
    assert [m["question"] for m in history["messages"]] == [QUESTION, "And on a long commute?"]
    shown = first.json()
    assert history["messages"][0]["answer"] == shown["answer"]
    assert history["messages"][0]["citations"] == shown["citations"]  # as shown, source_kind too


def test_another_users_thread_is_a_404_everywhere_and_stays_intact(world):
    cid = _ask(world, "a").json()["conversation_id"]
    world["as_user"]("b")
    assert world["client"].get(f"{BASE}/{cid}").status_code == 404
    assert world["client"].delete(f"{BASE}/{cid}").status_code == 404
    assert _ask(world, "b", question="And?", conversation_id=cid).status_code == 404
    assert world["client"].get(BASE).json()["total"] == 0
    world["as_user"]("a")
    assert len(world["client"].get(f"{BASE}/{cid}").json()["messages"]) == 1


def test_delete_removes_the_thread_and_the_flag_off_stores_nothing(world, monkeypatch):
    cid = _ask(world, "a").json()["conversation_id"]
    world["as_user"]("a")
    assert world["client"].delete(f"{BASE}/{cid}").status_code == 204
    assert world["client"].get(f"{BASE}/{cid}").status_code == 404
    monkeypatch.setattr(settings, "rag_conversations_enabled", False)
    off = _ask(world, "a")
    assert off.json()["conversation_id"] is None
    assert world["client"].get(BASE).status_code == 404


def test_a_brand_thread_is_not_a_creator_thread_for_a_dual_role_account(world, db):
    cid = _ask(world, "a").json()["conversation_id"]
    rows = db.scalars(sa.select(RagMessage).where(RagMessage.conversation_id == cid)).all()
    assert [r.role for r in rows] == ["BRAND"]


def test_deleting_a_user_deletes_their_threads(world, db):
    _ask(world, "a")
    lone = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(lone)
    db.flush()
    db.add(RagMessage(id=uuid4(), conversation_id=uuid4(), user_id=lone.id, role="BRAND",
                      question="q", answer="a", status="ANSWERED", citations=[]))
    db.flush()
    db.execute(sa.text("DELETE FROM users WHERE id = :u"), {"u": lone.id})
    assert db.scalar(sa.select(sa.func.count()).select_from(RagMessage)
                     .where(RagMessage.user_id == lone.id)) == 0
    assert db.scalar(sa.select(sa.func.count()).select_from(RagMessage)) == 1  # a's thread stays


def test_retention_on_postgres_removes_expired_and_over_cap_threads(world, db):
    user_id = world["a"]["user"].id
    now = datetime.now(UTC)
    ids = []
    for age in (200, 1, 2, 3):
        cid = uuid4()
        ids.append(cid)
        db.add(RagMessage(id=uuid4(), conversation_id=cid, user_id=user_id, role="BRAND",
                          question="q", answer="a", status="ANSWERED", citations=[],
                          created_at=now - timedelta(days=age)))
    db.flush()
    plan = retention.make_plan(db, days=90, max_threads=2, now=now)
    assert [c for _u, c in plan.expired] == [ids[0]] and [c for _u, c in plan.over_cap] == [ids[3]]
    assert retention.apply_plan(db, plan) == 2
    left = set(db.scalars(sa.select(RagMessage.conversation_id)))
    assert left == {ids[1], ids[2]}
