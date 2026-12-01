# ruff: noqa: F811  (pytest fixtures imported from test_knowledge_answer)
"""Data routing for /knowledge/ask (app/ai/routing.py): the question is user-typed, so it is real
data. Groq (LLM_FALLBACK_*) only with GROQ_ZDR_CONFIRMED=true, otherwise quoted passages and no
model call; never Gemini; names become placeholders before the call and come back after; the
route is logged (no text). Fake models, in-memory SQLite."""

from __future__ import annotations

from sqlalchemy import select

from app.ai.routing import DataKind, Placeholders, decide
from app.core.config import settings
from app.models.ai_execution_log import AIExecutionLog
from app.services import knowledge_api
from app.services.knowledge_answer import KnowledgeAnswerService, TTLCache
from tests.unit.test_knowledge_answer import (  # noqa: F401  (fixtures)
    CHUNKS,
    QUESTION,
    FakeLLM,
    FakeRetriever,
    answer_settings,
    answered,
    db,
)
from tests.unit.test_knowledge_answer import SCOPE as _SCOPE

GROQ = {"provider": "openai_compatible", "model": "groq-model", "base_url_host": "api.groq.com"}


def _service(db, route, llm=None, names=None):
    return KnowledgeAnswerService(db, None, chat_model=llm, cache=TTLCache(60),
                                  retriever=FakeRetriever(), llm_route=route, llm_info=GROQ,
                                  names=names)


def _log(db) -> AIExecutionLog:
    return db.scalars(select(AIExecutionLog)).one()


def test_ask_is_real_data_groq_only_with_zdr(monkeypatch):
    monkeypatch.setattr(settings, "groq_zdr_confirmed", False)
    assert knowledge_api.ask_route().name == "none"
    assert knowledge_api.ask_route().reason == "real_data_no_zdr"
    monkeypatch.setattr(settings, "groq_zdr_confirmed", True)
    monkeypatch.setattr(settings, "llm_fallback_provider", "openai_compatible")
    monkeypatch.setattr(settings, "llm_fallback_model", "m")
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "llm_fallback_api_key", SecretStr("k"))
    assert knowledge_api.ask_route().name == "fallback"
    assert knowledge_api.ask_route().reason == "real_data_zdr"


def test_without_zdr_no_model_is_called_and_the_answer_quotes(db):
    llm = FakeLLM(answered())
    result = _service(db, decide([DataKind.REAL], settings.model_copy(
        update={"groq_zdr_confirmed": False})), llm).answer(QUESTION, _SCOPE)
    assert llm.calls == []                                   # nothing sent anywhere
    assert result.fallback == "extractive" and result.error_category == "not_routed"
    assert result.status == "ANSWERED" and result.citations   # a quoted passage, cited
    details = _log(db).details
    assert details["llm_route"] == "none" and details["llm_route_reason"] == "real_data_no_zdr"


def test_with_zdr_groq_answers_with_names_as_placeholders(db):
    route = decide([DataKind.REAL], settings.model_copy(update={"groq_zdr_confirmed": True}),
                   fallback_ready=True)
    llm = FakeLLM(answered(text="BRAND_1 sells a box of 6 for ₹249."))
    names = Placeholders.build(brands=["Aurum Millet Bar"], people=["Priya Sharma"])
    result = _service(db, route, llm, names).answer(
        "Priya Sharma asks: how much does the Aurum Millet Bar box of 6 cost?", _SCOPE)
    sent = " ".join(str(m.content) for m in llm.calls[0])
    assert "Aurum Millet Bar" not in sent and "Priya Sharma" not in sent
    assert "BRAND_1" in sent and "PERSON_1" in sent
    assert result.fallback == "none" and result.answer == "Aurum Millet Bar sells a box of 6 for ₹249."
    log = _log(db)
    assert log.details["llm_route"] == "fallback"
    assert log.details["llm_route_reason"] == "real_data_zdr"
    assert log.provider == "openai_compatible" and log.model == "groq-model"
    assert "Aurum" not in str(log.details) and "Priya" not in str(log.details)


def test_an_injected_model_is_ignored_when_the_route_allows_none(db):
    llm = FakeLLM(answered())
    route = decide([DataKind.REAL], settings.model_copy(update={"groq_zdr_confirmed": False}))
    _service(db, route, llm).answer(QUESTION, _SCOPE)
    assert llm.calls == []


def test_batch_callers_without_a_route_are_unchanged(db):
    llm = FakeLLM(answered())
    svc = KnowledgeAnswerService(db, None, chat_model=llm, model_label="fake@low",
                                 cache=TTLCache(60), retriever=FakeRetriever(CHUNKS),
                                 interactive=False)
    result = svc.answer(QUESTION, _SCOPE)
    assert len(llm.calls) == 1 and result.fallback == "none"
    assert "llm_route" not in _log(db).details


def test_the_api_passes_the_route_groq_labels_and_the_askers_names(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4

    from app.ai.rag.scope import BrandScope
    from app.models.enums import UserRole

    monkeypatch.setattr(settings, "rag_conversations_enabled", False)  # not the local .env's

    seen = {}

    class Captured:
        def __init__(self, *args, **kwargs):
            seen.update(kwargs)

        def answer(self, *args, **kwargs):
            return SimpleNamespace(stages_ms={})

    brand = SimpleNamespace(id=uuid4(), brand_name="Glow Labs", contact_name="Asha Rao")
    monkeypatch.setattr(settings, "groq_zdr_confirmed", False)
    monkeypatch.setattr(settings, "rag_llm_enabled", False)
    monkeypatch.setattr(knowledge_api, "KnowledgeAnswerService", Captured)
    monkeypatch.setattr(knowledge_api, "limiter", lambda: SimpleNamespace(check=lambda u: None))
    monkeypatch.setattr(knowledge_api, "llm_gate", lambda: None)
    api = knowledge_api.KnowledgeApiService(None, encoder=object())
    monkeypatch.setattr(api, "_scope", lambda user, role: BrandScope(brand.id))
    monkeypatch.setattr(api, "_visible_product", lambda *a: None)
    monkeypatch.setattr(api, "_public", lambda result: "public")
    monkeypatch.setattr(api._brands, "get", lambda brand_id: brand)
    api.ask(SimpleNamespace(id=uuid4()), UserRole.BRAND, SimpleNamespace(
        question="q", campaign_id=None, product_id=None))
    assert seen["llm_route"].name == "none"
    assert seen["llm_info"]["model"] == settings.llm_fallback_model   # Groq labels, not Gemini
    assert seen["names"].tokens == {"Glow Labs": "BRAND_1", "Asha Rao": "PERSON_1"}


def test_run_3_prompt_v2_checks_evidence_on_the_text_as_sent(db, monkeypatch):
    from app.ai.prompts.knowledge_answer_v2 import AnswerOutputV2

    for name, value in (("rag_answer_prompt", "v2"), ("rag_router_rules", "run3"),
                        ("rag_extractive", "run3"), ("rag_max_excerpt_words", 150)):
        monkeypatch.setattr(settings, name, value)
    route = decide([DataKind.REAL], settings.model_copy(update={"groq_zdr_confirmed": True}),
                   fallback_ready=True)
    reply = AnswerOutputV2(scope="IN_SCOPE", scope_reason="price", status="ANSWERED",
                           answer="BRAND_1: a box of 6 costs ₹249.", citations=["c1"],
                           evidence_quotes=["BRAND_1 — Overview: A 40 g pack costs ₹45."],
                           language="en")
    llm = FakeLLM(reply)
    names = Placeholders.build(brands=["Aurum Millet Bar"])
    result = _service(db, route, llm, names).answer(QUESTION, _SCOPE)
    assert result.status == "ANSWERED" and result.fallback == "none"
    assert result.answer == "Aurum Millet Bar: a box of 6 costs ₹249."
