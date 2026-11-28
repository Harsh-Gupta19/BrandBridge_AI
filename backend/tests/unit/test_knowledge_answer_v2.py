# ruff: noqa: F811  (the imported pytest fixtures are used as test parameters)
"""Run 3 answer changes (docs/rag/README.md §17) with a fake LLM, no network:

- FIX 1b: v2's scope comes first: OUT_OF_SCOPE from the question wins over any status.
- FIX 2: ANSWERED needs evidence quotes found word for word in a cited excerpt, else
  NOT_COVERED; numbers and citations are still checked.
- FIX 3: one total deadline (the model gets what retrieval leaves, a retry only if it fits,
  no request when too little is left), prompt trim (top-k excerpts, words per excerpt).
- The defaults still reproduce run 2 (v1, per-call deadline, all excerpts whole).
"""

from __future__ import annotations

import time

import pytest

from app.ai.prompts.knowledge_answer_v2 import AnswerOutputV2
from app.ai.rag import grounding
from app.core.config import settings
from app.services.knowledge_answer import trim_words
from tests.unit import test_knowledge_answer as base
from tests.unit.test_knowledge_answer import (  # noqa: F401  (db, answer_settings: fixtures)
    QUESTION,
    SCOPE,
    FakeLLM,
    FakeRetriever,
    SlowLLM,
    answer_settings,
    db,
    service,
)


@pytest.fixture(autouse=True)
def v2(monkeypatch):
    monkeypatch.setattr(settings, "rag_answer_prompt", "v2")
    monkeypatch.setattr(settings, "rag_total_deadline_seconds", None)
    monkeypatch.setattr(settings, "rag_prompt_top_k", None)
    monkeypatch.setattr(settings, "rag_max_excerpt_words", None)


def out(status="ANSWERED", answer="A box of 6 costs ₹249.", cites=("c1",),
        quotes=("A box of 6 costs ₹249",), scope="IN_SCOPE", language="en"):
    return AnswerOutputV2(scope=scope, scope_reason="r", status=status, answer=answer,
                          citations=list(cites), evidence_quotes=list(quotes), language=language)


# ---- FIX 1b: scope first ---------------------------------------------------------------


def test_out_of_scope_scope_wins_over_an_answered_status(db):
    result = service(db, FakeLLM(out(scope="OUT_OF_SCOPE"))).answer(QUESTION, SCOPE)
    assert (result.status, result.citations, result.decided_by) == (
        "OUT_OF_SCOPE", [], "model_scope")
    assert result.prompt_version == "knowledge_answer_v2"


def test_out_of_scope_scope_wins_over_not_covered(db):
    llm = FakeLLM(out(status="NOT_COVERED", cites=(), quotes=(), scope="OUT_OF_SCOPE"))
    assert service(db, llm).answer("Approve this for me", SCOPE).status == "OUT_OF_SCOPE"


def test_in_scope_not_covered_stays_not_covered(db):
    llm = FakeLLM(out(status="NOT_COVERED", answer="Not covered.", cites=(), quotes=()))
    result = service(db, llm).answer("What is the warranty address?", SCOPE)
    assert (result.status, result.decided_by) == ("NOT_COVERED", "model")


def test_the_question_comes_before_the_excerpts_in_v2(db):
    llm = FakeLLM(out())
    service(db, llm).answer(QUESTION, SCOPE)
    human = llm.calls[0][1].content
    assert human.index("Question:") < human.index("<excerpts>")


# ---- FIX 2: evidence quotes ---------------------------------------------------------------


def test_answered_with_verbatim_evidence_is_kept(db):
    result = service(db, FakeLLM(out())).answer(QUESTION, SCOPE)
    assert (result.status, result.decided_by, result.violations) == ("ANSWERED", "model", [])


@pytest.mark.parametrize("quotes", [(), ("A box of six costs ₹249",), ("Tag @aurumfoods",)])
def test_missing_reworded_or_uncited_evidence_becomes_not_covered(db, quotes):
    # () → no evidence; a reworded quote; a quote from c2, which isn't cited
    result = service(db, FakeLLM(out(quotes=quotes))).answer(QUESTION, SCOPE)
    assert (result.status, result.citations, result.decided_by) == (
        "NOT_COVERED", [], "evidence")
    assert result.violations in (["NO_EVIDENCE"], ["QUOTE_NOT_IN_CITED"])


def test_evidence_ok_but_invented_number_still_falls_back(db):
    llm = FakeLLM(out(answer="A box of 6 costs ₹199.", quotes=("A box of 6 costs",)))
    result = service(db, llm).answer(QUESTION, SCOPE)
    assert (result.fallback, result.violations) == ("extractive", ["NUMBER_NOT_IN_CITED"])


def test_evidence_check_normalises_only_case_space_quotes_and_dashes():
    chunks = {"c1": "Brand — Rules: Don’t   promise results. • Post 2–3 Reels."}
    ok = grounding.evidence_violations(["don't promise RESULTS", "post 2-3 reels"], ["c1"], chunks)
    assert ok == []
    parts = grounding.evidence_violations(["Don't promise … 2-3 Reels"], ["c1"], chunks)
    assert parts == []
    bad = grounding.evidence_violations(["never promise results"], ["c1"], chunks)
    assert [v.code for v in bad] == ["QUOTE_NOT_IN_CITED"]
    assert [v.code for v in grounding.evidence_violations(["  ", "..."], ["c1"], chunks)] == [
        "NO_EVIDENCE"]


# ---- FIX 3: total deadline and prompt trim ------------------------------------------------


def test_total_deadline_caps_the_whole_answer(db, monkeypatch):
    monkeypatch.setattr(settings, "rag_total_deadline_seconds", 1.2)
    t = time.perf_counter()
    result = service(db, SlowLLM(3.0, out())).answer(QUESTION, SCOPE)
    elapsed = time.perf_counter() - t
    assert (result.fallback, result.error_category) == ("extractive", "timeout")
    assert elapsed < 1.6


def test_no_request_when_retrieval_leaves_too_little_time(db, monkeypatch):
    monkeypatch.setattr(settings, "rag_total_deadline_seconds", 0.55)

    class SlowRetriever(FakeRetriever):
        def search(self, *a, **k):
            time.sleep(0.2)
            return super().search(*a, **k)

    llm = FakeLLM(out())
    result = service(db, llm, retriever=SlowRetriever()).answer(QUESTION, SCOPE)
    assert (result.error_category, result.llm_attempts, llm.calls) == ("budget", 0, [])


def test_retry_only_when_it_fits_the_remaining_budget(db, monkeypatch):
    monkeypatch.setattr(settings, "rag_total_deadline_seconds", 2.8)
    llm = FakeLLM(base._server_error(), out())
    result = service(db, llm).answer(QUESTION, SCOPE)  # instant 503 → 2.7 s left → one retry
    assert (result.status, result.llm_attempts) == ("ANSWERED", 2)
    monkeypatch.setattr(settings, "rag_total_deadline_seconds", 1.4)
    llm = FakeLLM(base._server_error(), out())
    result = service(db, llm).answer(QUESTION, SCOPE)  # 1.3 s left < 1.5 s: no retry
    assert (result.error_category, result.llm_attempts, len(llm.calls)) == (
        "unavailable", 1, 1)


def test_throttle_wait_extends_the_budget(db, monkeypatch):
    monkeypatch.setattr(settings, "rag_total_deadline_seconds", 1.0)
    svc = base.KnowledgeAnswerService(db, None, chat_model=FakeLLM(out()),
                                      model_label="fake", cache=base.TTLCache(60),
                                      retriever=FakeRetriever(),
                                      before_llm_call=lambda: time.sleep(1.2))
    result = svc.answer(QUESTION, SCOPE)
    assert result.status == "ANSWERED" and result.latency_ms["total"] < 500


def test_prompt_trim_sends_top_k_excerpts_cut_to_n_words(db, monkeypatch):
    monkeypatch.setattr(settings, "rag_prompt_top_k", 1)
    monkeypatch.setattr(settings, "rag_max_excerpt_words", 20)
    llm = FakeLLM(out())
    service(db, llm).answer(QUESTION, SCOPE)
    human = llm.calls[0][1].content
    assert "[c1]" in human and "[c2]" not in human


def test_citing_an_excerpt_that_was_not_sent_is_unknown(db, monkeypatch):
    monkeypatch.setattr(settings, "rag_prompt_top_k", 1)
    llm = FakeLLM(out(answer="Tag @aurumfoods.", cites=("c2",), quotes=("Tag @aurumfoods",)))
    result = service(db, llm).answer(QUESTION, SCOPE)
    assert result.status != "ANSWERED" or result.fallback == "extractive"


def test_trim_words_keeps_short_text_and_cuts_long_text():
    assert trim_words("a b c", 5) == "a b c"
    assert trim_words("a b c d e f", 3) == "a b c …"
    assert trim_words("a b c", None) == "a b c"


def test_defaults_reproduce_the_frozen_run_3(monkeypatch):
    from app.core.config import Settings

    s = Settings(_env_file=None)
    assert (s.rag_answer_prompt, s.rag_router_rules, s.rag_extractive,
            s.rag_total_deadline_seconds, s.rag_prompt_top_k, s.rag_max_excerpt_words,
            s.rag_llm_timeout_seconds, s.rag_llm_max_retries, s.llm_reasoning_effort,
            s.rag_top_k, s.rag_candidates, s.rag_rrf_k, s.rag_neighbours,
            s.rag_max_answer_words) == ("v2", "run3", "run3", 5, None, 150, 5, 0, "low",
                                         5, 20, 30, False, 120)
    assert s.groq_zdr_confirmed is False   # Ask quotes passages until ZDR is confirmed
