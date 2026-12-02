"""POST /knowledge/ask without a database: the feature flag, auth, validation, 429 messages,
the public response shape, and the in-process limits (users and the model-call gate)."""

from __future__ import annotations

import threading
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1.endpoints import knowledge as endpoint
from app.core.config import settings
from app.schemas.knowledge import KnowledgeAnswerOut
from app.services.knowledge_api import KnowledgeNotFound, KnowledgeRateLimited
from app.services.knowledge_limits import LLMGate, RateLimited, UserRateLimiter

PUBLIC = {"status", "answer", "route", "target", "fallback", "language", "citations",
          "disclaimer", "conversation_id", "cache_hit", "prompt_version", "latency_ms"}


class FakeService:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def ask(self, user, role, body):
        self.calls.append((role, body))
        if self.error:
            raise self.error
        return self.result


def answer(**overrides) -> KnowledgeAnswerOut:
    data = dict(status="OUT_OF_SCOPE", answer="Use Search to find creators.", route="SEARCH",
                target="search", fallback="none", language="en", citations=[],
                cache_hit=False, prompt_version="knowledge_answer_v1", latency_ms=12)
    return KnowledgeAnswerOut(**{**data, **overrides})


def client(monkeypatch, service=None, *, enabled=True, user=True) -> TestClient:
    monkeypatch.setattr(settings, "rag_enabled", enabled)
    app = FastAPI()
    app.include_router(endpoint.router, prefix="/api/v1")
    app.dependency_overrides[endpoint.get_knowledge_service] = lambda: service or FakeService(
        answer())
    if user:
        roles = {"BRAND"}
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=uuid4(), has_role=lambda role: role.value in roles)
    return TestClient(app)


ASK = "/api/v1/knowledge/ask"


def test_flag_off_is_404_even_without_auth(monkeypatch):
    response = client(monkeypatch, enabled=False, user=False).post(ASK, json={"question": "Price?"})
    assert response.status_code == 404


def test_auth_is_required(monkeypatch):
    response = client(monkeypatch, user=False).post(ASK, json={"question": "What is the price?"})
    assert response.status_code == 401


@pytest.mark.parametrize("question", ["hi", "  a ", "x" * 501, ""])
def test_question_length_is_validated_after_trimming(monkeypatch, question):
    response = client(monkeypatch).post(ASK, json={"question": question})
    assert response.status_code == 422


def test_question_is_trimmed_and_ids_are_uuids(monkeypatch):
    service = FakeService(answer())
    http = client(monkeypatch, service)
    assert http.post(ASK, json={"question": "  What is the price?  "}).status_code == 200
    assert service.calls[0][1].question == "What is the price?"
    assert http.post(ASK, json={"question": "Price?", "campaign_id": "x"}).status_code == 422


def test_marketplace_route_returns_its_target_and_only_public_fields(monkeypatch):
    body = client(monkeypatch).post(ASK, json={"question": "Find me creators"}).json()
    assert set(body) == PUBLIC
    assert (body["route"], body["target"]) == ("SEARCH", "search")


@pytest.mark.parametrize(("window", "message"), [
    ("minute", "Wait a minute"), ("day", "today's limit")])
def test_rate_limits_are_429_with_a_friendly_message(monkeypatch, window, message):
    response = client(monkeypatch, FakeService(error=KnowledgeRateLimited(window))).post(
        ASK, json={"question": "What is the price?"})
    assert response.status_code == 429 and message in response.json()["detail"]


def test_not_visible_is_a_plain_404(monkeypatch):
    response = client(monkeypatch, FakeService(error=KnowledgeNotFound("campaign"))).post(
        ASK, json={"question": "What is the price?", "campaign_id": str(uuid4())})
    assert response.status_code == 404 and response.json()["detail"] == "Not found."


def test_an_inactive_role_header_is_refused(monkeypatch):
    response = client(monkeypatch).post(ASK, json={"question": "What is the price?"},
                                        headers={"X-Active-Role": "CREATOR"})
    assert response.status_code == 403


# ---- limits ---------------------------------------------------------------------------


def test_user_limiter_per_minute_and_per_day():
    now, today = [0.0], [date(2026, 11, 23)]
    limiter = UserRateLimiter(2, 3, clock=lambda: now[0], today=lambda: today[0])
    limiter.check("u1")
    limiter.check("u1")
    with pytest.raises(RateLimited) as minute:
        limiter.check("u1")
    assert minute.value.window == "minute"
    limiter.check("u2")  # other users aren't affected
    now[0] = 61
    limiter.check("u1")  # a new minute; third request today
    with pytest.raises(RateLimited) as day:
        limiter.check("u1")
    assert day.value.window == "day"
    today[0] = date(2026, 11, 24)  # midnight Pacific: a new day
    limiter.check("u1")


def test_gate_busy_when_no_slot_within_the_wait():
    gate = LLMGate(1, 100, wait_seconds=0.1)
    assert gate.acquire() is None
    holder = threading.Event()

    def other():
        holder.set()
        assert gate.acquire() == "busy"

    thread = threading.Thread(target=other)
    thread.start()
    thread.join()
    assert holder.is_set()
    gate.release()
    assert gate.acquire() is None
    gate.release()


def test_gate_daily_cap_resets_on_a_new_pacific_day():
    today = [date(2026, 11, 23)]
    gate = LLMGate(4, 2, today=lambda: today[0])
    for _ in range(2):
        assert gate.acquire() is None
        gate.release()
    assert gate.acquire() == "daily_limit" and gate.used_today == 2
    today[0] = date(2026, 11, 24)
    assert gate.acquire() is None
    gate.release()
