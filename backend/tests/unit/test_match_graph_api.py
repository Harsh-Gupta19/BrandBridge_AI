"""/ai/campaign-match routes without a database: the three flags, brand-only access, validation,
error mapping and the correlation id handed to the service."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1.endpoints import ai_workflow as endpoint
from app.core.config import settings
from app.core.errors import CorrelationIdMiddleware
from app.schemas.ai_workflow import CampaignMatchRunOut
from app.services.campaign_match_workflow import WorkflowConflict, WorkflowNotFound

RUN, CAMPAIGN = uuid4(), uuid4()
BASE = "/api/v1/ai/campaign-match"


class FakeWorkflow:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    def _answer(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if self.error:
            raise self.error
        state = {"start": "waiting_for_approval", "approve": "completed",
                 "reject": "rejected", "get": "waiting_for_approval"}[name]
        return CampaignMatchRunOut(run_id=RUN, campaign_id=CAMPAIGN, state=state)

    def start(self, *a, **k):
        return self._answer("start", *a, **k)

    def approve(self, *a, **k):
        return self._answer("approve", *a, **k)

    def reject(self, *a, **k):
        return self._answer("reject", *a, **k)

    def get(self, *a, **k):
        return self._answer("get", *a, **k)


def client(monkeypatch, *, service=None, flags=(True, True, True), role="BRAND", user=True):
    for name, value in zip(("ai_workflow_enabled", "ai_chains_enabled", "matching_v2_enabled"),
                           flags, strict=True):
        monkeypatch.setattr(settings, name, value)
    app = FastAPI()
    app.add_middleware(CorrelationIdMiddleware)
    app.include_router(endpoint.router, prefix="/api/v1")
    fake = service or FakeWorkflow()
    app.dependency_overrides[endpoint.get_workflow] = (lambda f: lambda: f)(fake)
    if user:
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=uuid4(), has_role=lambda r: r.value == role)
    return TestClient(app), fake


@pytest.mark.parametrize("flags", [(False, True, True), (True, False, True), (True, True, False)])
def test_every_flag_is_needed(monkeypatch, flags):
    c, _ = client(monkeypatch, flags=flags, user=False)
    assert c.post(BASE, json={"campaign_id": str(CAMPAIGN)}).status_code == 404


def test_auth_and_brand_only(monkeypatch):
    assert client(monkeypatch, user=False)[0].get(f"{BASE}/{RUN}").status_code == 401
    c, _ = client(monkeypatch, role="CREATOR")
    assert c.post(BASE, json={"campaign_id": str(CAMPAIGN)}).status_code == 403


def test_start_approve_reject_get(monkeypatch):
    c, fake = client(monkeypatch)
    started = c.post(BASE, json={"campaign_id": str(CAMPAIGN)},
                     headers={"X-Correlation-ID": "run-1"})
    assert started.status_code == 200 and started.json()["state"] == "waiting_for_approval"
    assert fake.calls[0][2]["correlation_id"] == "run-1"
    picked = [str(uuid4())]
    approved = c.post(f"{BASE}/{RUN}/approve", json={"creator_ids": picked})
    assert approved.json()["state"] == "completed"
    assert [str(x) for x in fake.calls[1][1][2]] == picked
    assert c.post(f"{BASE}/{RUN}/reject").json()["state"] == "rejected"
    assert c.get(f"{BASE}/{RUN}").status_code == 200


def test_approve_needs_at_least_one_creator(monkeypatch):
    c, _ = client(monkeypatch)
    assert c.post(f"{BASE}/{RUN}/approve", json={"creator_ids": []}).status_code == 422


@pytest.mark.parametrize("error, code", [(WorkflowNotFound("Run not found."), 404),
                                         (WorkflowConflict("Not waiting."), 409)])
def test_errors(monkeypatch, error, code):
    c, _ = client(monkeypatch, service=FakeWorkflow(error))
    assert c.post(f"{BASE}/{RUN}/reject").status_code == code
