"""LangChain chain routes without a database: the flags, auth, roles, error mapping and the
correlation id handed to the services."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1.endpoints import ai as endpoint
from app.core.config import settings
from app.core.errors import CorrelationIdMiddleware
from app.schemas.ai import (
    AIRunOut,
    BriefDraftOut,
    BriefSummaryOut,
    MatchExplanationOut,
    ProposalDraftOut,
)
from app.services.ai_runs import AIRunNotFound
from app.services.brief_parse import BriefParseNotFound, BriefParseRejected
from app.services.discovery import DiscoveryNotFound

C, R = uuid4(), uuid4()
EXPLAIN = f"/api/v1/matches/{C}/{R}/explain"
BRIEF = f"/api/v1/matches/{C}/{R}/brief-summary"
DRAFT = "/api/v1/ai/proposals/draft"
PARSE = f"/api/v1/campaigns/{C}/parse-brief"
RUN = f"/api/v1/ai/runs/{uuid4()}"
BODY = {"campaign_id": str(C), "creator_id": str(R)}


class FakeService:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.kwargs = result, error, {}

    def _answer(self, *args, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.result

    explain = draft = parse = get = summarise = _answer


def client(monkeypatch, *, service=None, chains=True, matching=True, role="BRAND",
           user=True) -> TestClient:
    monkeypatch.setattr(settings, "ai_chains_enabled", chains)
    monkeypatch.setattr(settings, "matching_v2_enabled", matching)
    app = FastAPI()
    app.add_middleware(CorrelationIdMiddleware)
    app.include_router(endpoint.router, prefix="/api/v1")
    fake = service or FakeService()
    for dep in (endpoint.get_explanation_service, endpoint.get_proposal_service,
                endpoint.get_brief_service, endpoint.get_run_service,
                endpoint.get_brief_summary_service):
        # A closure, not a default argument: FastAPI deep-copies parameter defaults.
        app.dependency_overrides[dep] = (lambda f: lambda: f)(fake)
    if user:
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=uuid4(), has_role=lambda r: r.value == role)
    return TestClient(app)


EXPLANATION = MatchExplanationOut(summary="Overall match: 72 %.", source="template",
                                  prompt_version="explain_match_v1")


def test_flag_off_is_404_even_without_auth(monkeypatch):
    c = client(monkeypatch, chains=False, user=False)
    assert c.post(EXPLAIN).status_code == 404
    assert c.post(PARSE).status_code == 404
    assert c.get(RUN).status_code == 404


def test_match_routes_also_need_matching(monkeypatch):
    c = client(monkeypatch, matching=False, service=FakeService(EXPLANATION))
    assert c.post(EXPLAIN).status_code == 404
    assert c.post(DRAFT, json=BODY).status_code == 404


def test_auth_is_required(monkeypatch):
    c = client(monkeypatch, user=False)
    assert c.post(EXPLAIN).status_code == 401 and c.get(RUN).status_code == 401


@pytest.mark.parametrize("role", ["BRAND", "CREATOR"])
def test_explanation_for_both_sides_with_the_correlation_id(monkeypatch, role):
    fake = FakeService(EXPLANATION)
    response = client(monkeypatch, service=fake, role=role).post(
        EXPLAIN, headers={"X-Correlation-ID": "abc123"})
    assert response.status_code == 200 and response.json()["source"] == "template"
    assert fake.kwargs["correlation_id"] == "abc123"


def test_explanation_not_found(monkeypatch):
    c = client(monkeypatch, service=FakeService(error=DiscoveryNotFound("No stored match.")))
    response = c.post(EXPLAIN)
    assert response.status_code == 404 and response.json()["detail"] == "No stored match."


@pytest.mark.parametrize("role", ["BRAND", "CREATOR"])
def test_draft_for_both_sides(monkeypatch, role):
    out = ProposalDraftOut(sender=role.lower(), subject="Hi", message="Hello", source="ai",
                           prompt_version="proposal_draft_v1")
    response = client(monkeypatch, service=FakeService(out), role=role).post(DRAFT, json=BODY)
    assert response.status_code == 200 and response.json()["sent"] is False


def test_draft_not_found(monkeypatch):
    c = client(monkeypatch, service=FakeService(error=DiscoveryNotFound("Match not found.")))
    assert c.post(DRAFT, json=BODY).status_code == 404


def test_parse_brief(monkeypatch):
    out = BriefDraftOut(campaign_id=C, parser_version="campaign_parser_v1", ai_used=True)
    response = client(monkeypatch, service=FakeService(out)).post(PARSE)
    assert response.status_code == 200 and response.json()["requires_confirmation"] is True


def test_parse_brief_is_for_brands(monkeypatch):
    assert client(monkeypatch, role="CREATOR").post(PARSE).status_code == 403


@pytest.mark.parametrize("error, code", [(BriefParseNotFound("Campaign not found."), 404),
                                         (BriefParseRejected("Write the brief first."), 409)])
def test_parse_brief_errors(monkeypatch, error, code):
    assert client(monkeypatch, service=FakeService(error=error)).post(PARSE).status_code == code


def test_run_status(monkeypatch):
    out = AIRunOut(id=uuid4(), workflow_type="EXPLAIN", status="OK", fallback=False,
                   created_at=datetime.now(UTC))
    response = client(monkeypatch, service=FakeService(out)).get(RUN)
    assert response.status_code == 200 and response.json()["fallback"] is False
    missing = client(monkeypatch, service=FakeService(error=AIRunNotFound("Run not found.")))
    assert missing.get(RUN).status_code == 404


def test_the_brief_in_short_for_the_pair_behind_both_flags(monkeypatch):
    out = BriefSummaryOut(points=["Make 3 reels."], source="ai", prompt_version="brief_summary_v1")
    fake = FakeService(out)
    response = client(monkeypatch, service=fake, role="CREATOR").post(
        BRIEF, headers={"X-Correlation-ID": "b12"})
    assert response.status_code == 200 and response.json()["points"] == ["Make 3 reels."]
    assert fake.kwargs["correlation_id"] == "b12"
    assert client(monkeypatch, matching=False).post(BRIEF).status_code == 404
    assert client(monkeypatch, chains=False).post(BRIEF).status_code == 404
    missing = client(monkeypatch, service=FakeService(error=DiscoveryNotFound("No match.")))
    assert missing.post(BRIEF).status_code == 404
