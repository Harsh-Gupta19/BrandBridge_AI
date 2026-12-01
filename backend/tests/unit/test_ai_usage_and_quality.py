"""Task C scripts: the read-only usage report and the evening quality check (no real model)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.ai.prompts.agreement_draft_v1 import AgreementDraftOutput
from app.ai.prompts.brief_summary_v1 import BriefSummaryOutput
from app.ai.prompts.campaign_parser_v1 import BriefDraftOutput
from app.ai.prompts.explain_match_v1 import ExplanationOutput
from app.ai.prompts.proposal_draft_v1 import ProposalDraftOutput
from app.database.base import Base
from app.models.ai_execution_log import AIExecutionLog
from app.repositories.ai_log_repo import AILogRepository
from app.services import ai_usage
from scripts.ops import ai_quality_check as quality
from scripts.ops import ai_usage_report as usage_cli
from tests.unit.test_ai_chains import FakeLLM


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw) -> str:
    return "JSON"


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=[Base.metadata.tables["ai_execution_logs"]])
    session = sessionmaker(bind=engine, autoflush=False)()
    yield session
    session.close()
    engine.dispose()


def log(db, *, day: datetime, workflow="EXPLAIN", model="qwen/qwen3.8-27b", tin=900, tout=300,
        status="OK"):
    db.add(AIExecutionLog(id=uuid4(), workflow_type=workflow, model=model, input_tokens=tin,
                          output_tokens=tout, status=status, details={}, created_at=day,
                          provider="openai_compatible" if model else None))


# ---- usage report ----------------------------------------------------------------------------

def test_usage_rows_report_and_projection(db):
    d1, d2 = datetime(2026, 11, 28, 10, tzinfo=UTC), datetime(2026, 11, 29, 10, tzinfo=UTC)
    log(db, day=d1, model="gemini-3.5-flash-lite", tin=1000, tout=200)
    log(db, day=d1, model=None, tin=None, tout=None, status="FALLBACK")
    for _ in range(3):
        log(db, day=d2)
    log(db, day=d2, workflow="RAG_ASK", model="qwen/qwen3.8-27b", tin=500, tout=100)
    log(db, day=d2 - timedelta(days=30))  # outside the window
    db.commit()
    rows = AILogRepository(db).usage_by_day(datetime(2026, 11, 22, tzinfo=UTC))
    report = ai_usage.build(rows)
    assert report.days == [date(2026, 11, 28), date(2026, 11, 29)]
    assert report.by_workflow["EXPLAIN"].calls == 5 and report.by_workflow["EXPLAIN"].templates == 1
    assert report.by_workflow["RAG_ASK"].tokens == 600
    lines = ai_usage.limit_lines(report, gemini_models=["gemini-3.5-flash-lite"],
                                 groq_models=["qwen/qwen3.8-27b"])
    assert any("gemini" in line and "of ~500 requests" in line for line in lines)
    assert any("(none)" in line and "no model called" in line for line in lines)
    groq_day = next(line for line in lines if "2026-11-29" in line and "qwen" in line)
    assert "tokens    4,200" in groq_day  # 3 chain calls + RAG on that model, per day
    p = ai_usage.projection(report)  # chains only (RAG unchanged)
    assert p["max_requests"] == 3 and p["max_tokens"] == 3600 and p["avg_requests"] == 2.0


def test_provider_of():
    assert ai_usage.provider_of("gemini-3.5-flash-lite") == "gemini"
    assert ai_usage.provider_of("openai/gpt-oss-120b") == "groq"
    assert ai_usage.provider_of(None) == "none"
    assert ai_usage.provider_of("my-model", gemini_models=["my-model"]) == "gemini"


def test_usage_script_prints_the_report(db):
    log(db, day=datetime(2026, 11, 29, 9, tzinfo=UTC))
    db.commit()
    out: list[str] = []

    @contextmanager
    def session():
        yield db

    deps = usage_cli.Deps(session=session, out=out.append,
                          target=lambda: ("127.0.0.1", 5432, "/x"),
                          now=lambda: datetime(2026, 11, 30, tzinfo=UTC))
    assert usage_cli.main(["--days", "7"], deps) == 0
    text = "\n".join(out)
    assert "read only" in text and "qwen/qwen3.8-27b" in text and "groq_first projection" in text


# ---- quality check ---------------------------------------------------------------------------

def test_fixtures_are_valid_and_distinct():
    seen = set()
    for i in range(10):
        case = quality.cases(i)
        assert set(case) == set(quality.CHAINS)
        seen.add(case["explain_match_v1"]["facts"])
        assert "34 December" not in case["proposal_draft_v1"]["facts"]
    assert len(seen) == 10


def test_plan_only_calls_nothing(monkeypatch):
    called = []
    monkeypatch.setattr(quality, "models", lambda which: {
        "primary fake": (lambda: called.append(1), lambda: {})})
    out: list[str] = []
    args = SimpleNamespace(run=False, models="both", cases=10)
    assert quality.run(args, out=out.append) == 0
    assert called == [] and any("plan only" in line for line in out)
    assert "5 chains x 10 cases x 1 model(s) = 50 calls" in out[0]


def answers(i: int) -> list:
    return [
        ExplanationOutput(summary=f"A {60 + i * 3} % match: budget fit {70 + i * 2} %."),
        ProposalDraftOutput(subject="Collaboration", message="Hi PERSON_1, a reel for BRAND_1?"
                            if i == 0 else "Hi, would you make a reel for us?"),
        AgreementDraftOutput(clauses=["Payment within 30 days.", "Live for 90 days."]),
        BriefDraftOutput(budget_min=19_000 + 1_000 * i, budget_max=999_999),
        BriefSummaryOutput(points=["Two reels and one story.", "Paid within 30 days."]),
    ]


def test_run_scores_valid_numbers_and_names_with_a_fake_model(monkeypatch):
    fake = FakeLLM(*[a for i in range(2) for a in answers(i)])
    order = list(quality.CHAINS)
    # FakeLLM replays in call order: chain by chain, case by case
    replay = []
    for chain_index, _ in enumerate(order):
        for i in range(2):
            replay.append(answers(i)[chain_index])
    fake.outputs = replay
    monkeypatch.setattr(quality, "models", lambda which: {"primary fake": (lambda: fake,
                                                                           lambda: {})})
    out: list[str] = []
    args = SimpleNamespace(run=True, models="primary", cases=2)
    assert quality.run(args, out=out.append, sleep=lambda s: None) == 0
    rows = {line.split(": ", 1)[0]: line for line in out if line.startswith("primary fake |")}
    assert '"valid_pct": 100' in rows["primary fake | explain_match_v1"]
    assert '"numbers_pct": 100' in rows["primary fake | explain_match_v1"]
    # case 0's proposal still holds placeholder tokens? No: the chain restores names first, so
    # a reply with BRAND_1 / PERSON_1 comes back with the real names (names 100 %).
    assert '"names_pct": 100' in rows["primary fake | proposal_draft_v1"]
    # the parser's 999,999 budget is not in the brief: numbers fail for both cases
    assert '"numbers_pct": 0' in rows["primary fake | campaign_parser_v1"]


def test_calls_are_named_after_the_model_under_test(monkeypatch):
    from app.ai.chains import base

    seen: list[str | None] = []
    fake = FakeLLM(*answers(0))
    original = base.extract_with_stats

    def spy(schema, messages, *, model=None, info=None, **kwargs):
        seen.append(info["model"])
        return original(schema, messages, model=model, info=info, **kwargs)

    monkeypatch.setattr(base, "extract_with_stats", spy)
    info = lambda: {"provider": "openai_compatible", "model": "groq-under-test",  # noqa: E731
                    "base_url_host": "api.groq.example"}
    monkeypatch.setattr(quality, "models", lambda which: {"primary x": (lambda: fake, info)})
    args = SimpleNamespace(run=True, models="primary", cases=1)
    assert quality.run(args, out=lambda _line: None, sleep=lambda s: None) == 0
    assert seen and set(seen) == {"groq-under-test"}
    assert base.model_info()["model"] != "groq-under-test"  # patch removed afterwards
