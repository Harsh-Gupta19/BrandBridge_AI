"""HPC Topic 2 P2: POST /knowledge/ask writes a step trace (and answers exactly the same).

The real KnowledgeApiService and KnowledgeAnswerService run with a fake retriever, a fake LLM and
an in-memory SQLite database (for the ai_execution_logs row), behind the profiler middleware.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.ai.prompts.knowledge_answer_v1 import AnswerOutput
from app.ai.rag.retrieve import RetrievedChunk
from app.ai.rag.scope import BrandScope
from app.api.deps import get_current_user
from app.api.v1.endpoints import knowledge as endpoint
from app.core.config import settings
from app.database.base import Base
from app.observability import db as hpc_db
from app.observability import steps
from app.observability.asgi import StepTraceMiddleware
from app.repositories.chunk_search_repo import Candidate, ChunkRow
from app.services import knowledge_api
from app.services.knowledge_answer import KnowledgeAnswerService, TTLCache
from app.services.knowledge_limits import LLMGate
from app.services.retrieval import Retriever


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw) -> str:
    return "JSON"


DOC = UUID(int=7)
CHUNKS = [
    RetrievedChunk(UUID(int=1), DOC, "Aurum Millet Bar", "Overview", 1, 1,
                   "Aurum Millet Bar — Overview: A 40 g pack costs ₹45. A box of 6 costs ₹249.",
                   0.033, 1, 0.91, 1),
    RetrievedChunk(UUID(int=2), DOC, "Aurum Millet Bar", "Tags", 2, 2,
                   "Aurum Millet Bar — Tags: use #AurumMillet in every paid post.",
                   0.031, 2, 0.88, 3),
]
QUESTION = "How much does the box of 6 cost?"


class FakeRetriever:
    def search(self, question, scope, k=None, mode="hybrid"):
        return SimpleNamespace(chunks=list(CHUNKS), mode="hybrid")


class FakeLLM:
    def with_structured_output(self, schema, *, method, include_raw):
        class Runnable:
            def invoke(self, messages):
                out = AnswerOutput(status="ANSWERED", answer="A box of 6 costs ₹249.",
                                   citations=["c1"], language="en")
                raw = AIMessage(content=out.model_dump_json(),
                                response_metadata={"finish_reason": "stop"},
                                usage_metadata={"input_tokens": 300, "output_tokens": 40,
                                                "total_tokens": 340})
                return {"raw": raw, "parsed": out, "parsing_error": None}
        return Runnable()


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f"))

    names = {"users", "brand_profiles", "brand_products", "campaigns", "ai_execution_logs"}
    Base.metadata.create_all(engine, tables=[t for n, t in Base.metadata.tables.items()
                                             if n in names])
    session = sessionmaker(bind=engine, autoflush=False)()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture()
def profiling(tmp_path):
    before = steps.enabled(), steps.trace_dir()
    steps.configure(enabled=True, trace_dir=tmp_path)
    hpc_db.install()
    yield tmp_path
    steps.configure(enabled=before[0], trace_dir=before[1])


def traces() -> list[dict]:
    path = steps.trace_file()
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def make_client(monkeypatch, db: Session, cache: TTLCache | None = None) -> TestClient:
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "rag_llm_enabled", True)
    monkeypatch.setattr(settings, "rag_answer_prompt", "v1")  # FakeLLM answers in v1's shape
    knowledge_api.reset_limits()
    brand = uuid4()

    def service() -> knowledge_api.KnowledgeApiService:
        answers = KnowledgeAnswerService(
            db, encoder=None, chat_model=FakeLLM(), model_label="fake@low",
            cache=cache or TTLCache(60), retriever=FakeRetriever(), llm_gate=LLMGate(4, 400))
        api = knowledge_api.KnowledgeApiService(db, answer_service=answers)
        api._scope = lambda user, role: BrandScope(brand)  # no profile tables needed
        api._chunks = SimpleNamespace(chunks=lambda ids: {
            c.chunk_id: SimpleNamespace(text=c.text, provenance=None, brand_name=None)
            for c in CHUNKS if c.chunk_id in ids})
        return api

    app = FastAPI()
    app.include_router(endpoint.router, prefix="/api/v1")
    app.dependency_overrides[endpoint.get_knowledge_service] = service
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=uuid4(), has_role=lambda role: role.value == "BRAND")
    app.add_middleware(StepTraceMiddleware)
    return TestClient(app)


ASK = "/api/v1/knowledge/ask"


def test_rag_request_writes_every_step(monkeypatch, db, profiling):
    response = make_client(monkeypatch, db).post(ASK, json={"question": QUESTION})
    assert response.status_code == 200, response.text
    [record] = traces()
    assert record["path"] == "POST /api/v1/knowledge/ask"
    assert response.headers[steps.TRACE_HEADER] == record["trace_id"]
    s = {x["name"]: x for x in record["steps"]}
    for name in ("rag.rate_limit", "rag.scope", "rag.service_init", "rag.answer", "rag.route",
                 "rag.retrieve", "rag.cache_lookup", "rag.llm_gate", "rag.build_prompt",
                 "rag.llm_call", "llm.attempt[1]", "rag.grounding_check", "rag.log_write",
                 "rag.public"):
        assert name in s, name
    # the tree: answer steps under rag.answer, the provider call under rag.llm_call even
    # though it runs on the rag-llm pool thread
    answer_id = s["rag.answer"]["id"]
    for name in ("rag.route", "rag.retrieve", "rag.cache_lookup", "rag.llm_call",
                 "rag.grounding_check", "rag.log_write"):
        assert s[name]["parent"] == answer_id, name
    attempt = s["llm.attempt[1]"]
    assert attempt["parent"] == s["rag.llm_call"]["id"]
    assert attempt["thread"].startswith("rag-llm")
    assert attempt["attrs"]["outcome"] == "ok" and attempt["attrs"]["method"] == "json_schema"
    assert attempt["attrs"]["tokens_in"] == 300 and attempt["attrs"]["tokens_out"] == 40
    llm = s["rag.llm_call"]["attrs"]
    assert (llm["outcome"], llm["attempts"], llm["tokens_out"]) == ("ok", 1, 40)
    assert s["rag.cache_lookup"]["attrs"]["cache_hit"] is False
    assert s["rag.build_prompt"]["attrs"]["prompt_chars"] > 0
    assert s["rag.retrieve"]["attrs"] == {"chunks": 2, "mode": "hybrid"}
    # the log INSERT and its COMMIT are DB round trips, charged to rag.log_write
    assert s["rag.log_write"]["attrs"]["db_round_trips"] >= 2
    assert record["totals"]["db_round_trips"] >= 2


def test_cache_hit_skips_the_llm_steps(monkeypatch, db, profiling):
    http = make_client(monkeypatch, db, cache=TTLCache(60))
    first = http.post(ASK, json={"question": QUESTION}).json()
    second = http.post(ASK, json={"question": QUESTION}).json()
    assert second["cache_hit"] is True and first["answer"] == second["answer"]
    miss, hit = ({x["name"]: x for x in t["steps"]} for t in traces())
    assert miss["rag.cache_lookup"]["attrs"]["cache_hit"] is False and "rag.llm_call" in miss
    assert hit["rag.cache_lookup"]["attrs"]["cache_hit"] is True
    assert "rag.llm_call" not in hit and "rag.build_prompt" not in hit


def test_answer_is_identical_with_profiling_on_and_off(monkeypatch, db, tmp_path):
    def ask() -> dict:
        body = make_client(monkeypatch, db).post(ASK, json={"question": QUESTION}).json()
        body.pop("latency_ms")
        return body

    steps.configure(enabled=False)
    off = ask()
    steps.configure(enabled=True, trace_dir=tmp_path)
    try:
        on = ask()
    finally:
        steps.configure(enabled=False)
    assert on == off


# ---- retrieval steps (the real Retriever with a fake repository and encoder) -----------


class FakeRepo:
    def vector_candidates(self, qvec, scope, n):
        return [Candidate(c.chunk_id, c.document_id, i, 0.9) for i, c in enumerate(CHUNKS, 1)]

    def keyword_candidates(self, query, scope, n):
        return [Candidate(CHUNKS[1].chunk_id, DOC, 1, 0.2)]

    def chunks(self, ids):
        return {c.chunk_id: ChunkRow(c.chunk_id, c.document_id, i, c.title,
                                     c.section_title, c.page_from, c.page_to, c.text) for i, c in enumerate(CHUNKS)
                if c.chunk_id in ids}

    def neighbours(self, rows):
        return {}


def test_retriever_steps(profiling):
    class Encoder:
        def query(self, text):
            return np.zeros(384, dtype=np.float32)

    retriever = Retriever(None, Encoder(), neighbours=True)
    retriever._repo = FakeRepo()
    with steps.trace("test.retrieve"):
        found = retriever.search(QUESTION, BrandScope(uuid4()))
    assert len(found.chunks) == 2
    s = {x["name"]: x for x in traces()[0]["steps"]}
    assert s["rag.encode_question"]["attrs"] == {"dims": 384}
    assert s["rag.sql_vector"]["attrs"]["rows"] == 2
    assert s["rag.sql_keyword"]["attrs"]["rows"] == 1
    for name in ("rag.rrf", "rag.load_chunks", "rag.neighbours"):
        assert name in s


def test_auth_dependency_is_a_step(profiling, monkeypatch):
    from app.api import deps

    user = SimpleNamespace(is_active=True)
    monkeypatch.setattr(deps, "decode_token", lambda token, expected_type: {"sub": str(uuid4())})
    service = SimpleNamespace(get_user=lambda user_id: user)
    with steps.trace("test.auth"):
        assert deps.get_current_user(SimpleNamespace(credentials="t"), service) is user
    assert [x["name"] for x in traces()[0]["steps"]] == ["auth"]


@pytest.mark.parametrize("path, route, expected", [
    ("/api/v1/knowledge/ask", "/knowledge/ask", "/api/v1/knowledge/ask"),
    ("/api/v1/creators/42", "/creators/{creator_id}", "/api/v1/creators/{creator_id}"),
    ("/items/42", "/items/{item_id}", "/items/{item_id}"),
    ("/health", "/health", "/health"),
    ("/files/a/b/c", "/files/{rest:path}", "/files/{rest:path}"),
])
def test_template_path(path, route, expected):
    from app.observability.asgi import template_path

    assert template_path(path, route) == expected
