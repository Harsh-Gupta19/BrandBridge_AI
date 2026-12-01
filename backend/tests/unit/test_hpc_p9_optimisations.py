"""HPC Topic 2 P9: each optimisation is off by default, and turning it on gives the same outputs
(only faster, or with the fixed failure path for O7)."""

from __future__ import annotations

import threading
import time
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel, SecretStr, ValidationError
from test_ai_chains import (
    ACTOR,
    CAMPAIGN,
    FakeLLM,
    db,  # noqa: F401 - pytest fixture
    detail,
    good_explanation,
    logs,
)

from app.ai import parallel
from app.ai.agents import nodes
from app.ai.chains import base
from app.ai.llm import provider, structured
from app.ai.prompts.explain_match_v1 import ExplanationOutput
from app.ai.routing import Route
from app.core.config import settings
from app.services.ai_data_router import DataRouter
from app.services.discovery import DiscoveryNotFound
from app.services.knowledge_answer import TTLCache
from app.services.match_explanation import MatchExplanationService

P9_FLAGS = ("ai_client_cache", "ai_parallel_explain_workers", "ai_chain_total_budget_seconds",
            "ai_repair_invalid_json")


@pytest.fixture(autouse=True)
def flags_off(monkeypatch):
    # the data route is tested in test_ai_routing.py; these tests cover the optimisations
    monkeypatch.setattr(DataRouter, "route", lambda self, subjects: Route("main", "all_synthetic"))
    for name in P9_FLAGS:
        monkeypatch.setattr(settings, name, type(getattr(settings, name))())
    provider.clear_client_cache()
    structured._working_method.clear()
    yield
    provider.clear_client_cache()


def test_every_p9_flag_is_off_by_default():
    from app.core.config import Settings

    defaults = Settings.model_fields
    # AI_CHAIN_TOTAL_BUDGET_SECONDS is shared with the groq_first routing, which needs a budget
    # (default 12 s); the other P9 settings are off.
    assert all(not defaults[name].default for name in P9_FLAGS
               if name != "ai_chain_total_budget_seconds")
    assert defaults["ai_chain_total_budget_seconds"].default == 12


# ---- O1: client cache, lazy fallback --------------------------------------------------------

@pytest.fixture()
def fake_init(monkeypatch):
    import langchain.chat_models as chat_models

    built = []

    def init_chat_model(**kwargs):
        built.append(kwargs)
        return object()

    monkeypatch.setattr(chat_models, "init_chat_model", init_chat_model)
    for name, value in {"llm_provider": "openai_compatible", "llm_model": "m",
                        "llm_base_url": "http://127.0.0.1:9/v1",
                        "llm_api_key": SecretStr("k1")}.items():
        monkeypatch.setattr(settings, name, value)
    return built


def test_o1_off_builds_a_new_client_every_time(fake_init):
    assert provider.get_chat_model() is not provider.get_chat_model()
    assert len(fake_init) == 2


def test_o1_on_reuses_the_client_per_settings_and_key(fake_init, monkeypatch):
    monkeypatch.setattr(settings, "ai_client_cache", True)
    first = provider.get_chat_model()
    assert provider.get_chat_model() is first and len(fake_init) == 1
    assert provider.get_chat_model(base.chain_settings()) is not first  # other timeout / tokens
    monkeypatch.setattr(settings, "llm_api_key", SecretStr("k2"))
    assert provider.get_chat_model() is not first  # a new key is a new client
    assert all("k1" not in repr(key) for key in provider._clients)  # only a fingerprint


def test_o1_never_shares_a_client_built_with_extras(fake_init, monkeypatch):
    monkeypatch.setattr(settings, "ai_client_cache", True)
    assert provider.get_chat_model(http_client=1) is not provider.get_chat_model(http_client=1)


def _count_builds(monkeypatch, primary):
    built = {"primary": 0, "fallback": 0}

    def chain_model(prompt=None):
        built["primary"] += 1
        return primary

    def chain_fallback_model(prompt=None):
        built["fallback"] += 1
        return FakeLLM(good_explanation())

    monkeypatch.setattr(base, "chain_model", chain_model)
    monkeypatch.setattr(base, "chain_fallback_model", chain_fallback_model)
    return built


@pytest.mark.parametrize("cache, fallback_builds", [(False, 1), (True, 0)])
def test_o1_builds_the_fallback_only_when_it_is_needed(monkeypatch, cache, fallback_builds):
    monkeypatch.setattr(settings, "ai_client_cache", cache)
    built = _count_builds(monkeypatch, FakeLLM(good_explanation()))
    run = base.run_chain(ExplanationOutput, [])
    assert run.ok and run.output == good_explanation() and run.fell_back_from is None
    assert built == {"primary": 1, "fallback": fallback_builds}


@pytest.mark.parametrize("cache", [False, True])
def test_o1_a_failed_primary_still_falls_back(monkeypatch, cache):
    monkeypatch.setattr(settings, "ai_client_cache", cache)
    built = _count_builds(monkeypatch, FakeLLM(TimeoutError("timed out")))
    run = base.run_chain(ExplanationOutput, [])
    assert run.ok and run.fell_back_from == "timeout" and built["fallback"] == 1


# ---- O2: explain calls overlapped, DB work in order on the request thread --------------------

class SlowLLM(FakeLLM):
    """Always the same good output, after ``delay`` seconds; safe to call from many threads."""

    def __init__(self, delay: float):
        super().__init__()
        self.delay, self.threads = delay, set()

    def with_structured_output(self, schema, *, method, include_raw):
        fake = self

        class Runnable:
            def invoke(self, messages):
                fake.threads.add(threading.current_thread().name)
                time.sleep(fake.delay)
                out = good_explanation()
                raw = AIMessage(content=out.model_dump_json(),
                                response_metadata={"finish_reason": "stop"})
                return {"raw": raw, "parsed": out, "parsing_error": None}

        return Runnable()


class PerCreatorDiscovery:
    """A different stored match per creator; records the threads it is called from."""

    def __init__(self, failing=None):
        self.failing, self.threads, self.details = failing, set(), {}

    def match_detail(self, campaign_id, creator_id, actor):
        self.threads.add(threading.current_thread().name)
        if creator_id == self.failing:
            raise DiscoveryNotFound("x")
        return self.details.setdefault(creator_id, detail(match_score_id=uuid4()))


def _service(session, llm, discovery):
    return MatchExplanationService(session, discovery=discovery, model=llm,
                                   cache=TTLCache(3600))


def _comparable(out):
    return out.model_dump(exclude={"run_id"})


def test_o2_explain_many_matches_the_loop_and_overlaps_the_calls(db):  # noqa: F811
    creators = [uuid4() for _ in range(4)]
    serial_discovery = PerCreatorDiscovery()
    loop_service = _service(db, SlowLLM(0.2), serial_discovery)
    started = time.perf_counter()
    loop = [loop_service.explain(CAMPAIGN, c, ACTOR) for c in creators]
    loop_s = time.perf_counter() - started
    rows_after_loop = len(logs(db))

    discovery = PerCreatorDiscovery()
    discovery.details = serial_discovery.details  # same stored matches, new (empty) cache
    llm = SlowLLM(0.2)
    started = time.perf_counter()
    many = _service(db, llm, discovery).explain_many(CAMPAIGN, creators, ACTOR, workers=4)
    many_s = time.perf_counter() - started

    assert [_comparable(o) for o in many] == [_comparable(o) for o in loop]
    assert len(logs(db)) == 2 * rows_after_loop == 8  # one row per creator, both ways
    assert all(o.run_id for o in many) and len({o.run_id for o in many}) == 4
    assert loop_s > 0.75 and many_s < 0.5  # 4 x 0.2 s one after another vs overlapped
    assert len(llm.threads) > 1 and threading.current_thread().name not in llm.threads
    assert discovery.threads == {threading.current_thread().name}  # DB reads stay here


def test_o2_cache_hits_are_answered_like_the_loop(db):  # noqa: F811
    creators = [uuid4() for _ in range(3)]
    discovery = PerCreatorDiscovery()
    service = _service(db, SlowLLM(0), discovery)
    service.explain(CAMPAIGN, creators[1], ACTOR)  # creator 1 is cached now
    many = service.explain_many(CAMPAIGN, creators, ACTOR, workers=3)
    assert [o.cache_hit for o in many] == [False, True, False]
    assert len(logs(db)) == 4


def test_o2_the_first_error_is_raised_in_order_after_the_rows_before_it(db):  # noqa: F811
    creators = [uuid4() for _ in range(4)]
    service = _service(db, SlowLLM(0), PerCreatorDiscovery(failing=creators[2]))
    with pytest.raises(DiscoveryNotFound):
        service.explain_many(CAMPAIGN, creators, ACTOR, workers=4)
    assert len(logs(db)) == 2  # creators 0 and 1, as the loop would have written


class Deps:
    def __init__(self, workers):
        self.explain_workers, self.calls = workers, []

    def explain(self, campaign_id, creator_id):
        self.calls.append(("one", creator_id))
        return {"summary": creator_id}

    def explain_many(self, campaign_id, creator_ids, workers):
        self.calls.append(("many", tuple(creator_ids), workers))
        return [{"summary": c} for c in creator_ids]


@pytest.mark.parametrize("workers, kind", [(0, "one"), (1, "one"), (5, "many")])
def test_o2_the_node_gives_the_same_state_either_way(workers, kind):
    state = {"campaign_id": "c", "candidates": [{"creator_id": x, "rank": i}
                                                for i, x in enumerate("abc")]}
    deps = Deps(workers)
    changes = nodes.generate_explanation(state, deps)
    assert changes == {"explanation_objects": {x: {"summary": x} for x in "abc"}}
    assert {c[0] for c in deps.calls} == {kind}


def test_ordered_map_keeps_order_and_catches_each_error():
    def fn(x):
        time.sleep(0.05 * (3 - x))  # later items finish first
        if x == 1:
            raise ValueError("one")
        return x * 10

    out = parallel.ordered_map(fn, [0, 1, 2], workers=3)
    assert out[0] == 0 and out[2] == 20 and isinstance(out[1], parallel.Failed)
    with pytest.raises(ValueError):
        parallel.unwrap(out[1])
    assert parallel.ordered_map(fn, [0, 2], workers=1) == [0, 20]


# ---- O3: one deadline for the whole chain run ----------------------------------------------

def test_o3_off_waits_for_the_slow_call(monkeypatch):
    _count_builds(monkeypatch, SlowLLM(0.4))
    started = time.perf_counter()
    run = base.run_chain(ExplanationOutput, [])
    assert run.ok and time.perf_counter() - started >= 0.4


def test_o3_a_generous_budget_changes_nothing(monkeypatch):
    monkeypatch.setattr(settings, "ai_chain_total_budget_seconds", 5)
    _count_builds(monkeypatch, SlowLLM(0.05))
    run = base.run_chain(ExplanationOutput, [])
    assert run.ok and run.output == good_explanation() and run.fell_back_from is None


def test_o3_the_deadline_ends_the_run_when_there_is_no_fallback(monkeypatch):
    monkeypatch.setattr(settings, "ai_chain_total_budget_seconds", 0.3)
    built = _count_builds(monkeypatch, SlowLLM(1.2))
    monkeypatch.setattr(base, "chain_fallback_model", lambda prompt=None: None)
    started = time.perf_counter()
    run = base.run_chain(ExplanationOutput, [])
    assert time.perf_counter() - started < 0.6  # not the 1.2 s of the slow call
    assert not run.ok and run.failure == "timeout" and built["primary"] == 1
    time.sleep(1.0)  # let the abandoned call finish before the test's logging is torn down


def test_o3_a_slow_first_provider_leaves_time_for_the_fallback(monkeypatch):
    monkeypatch.setattr(settings, "ai_chain_total_budget_seconds", 0.4)
    _count_builds(monkeypatch, SlowLLM(1.2))  # the fallback answers at once
    started = time.perf_counter()
    run = base.run_chain(ExplanationOutput, [])
    took = time.perf_counter() - started
    assert run.ok and run.fell_back_from == "timeout"
    assert 0.15 < took < 0.4  # the first provider got half the budget (0.2 s)
    time.sleep(1.0)


# ---- O7: broken JSON gets the repair retry ---------------------------------------------------

def _validation_error(text: str) -> ValidationError:
    class Shape(BaseModel):
        summary: str

    try:
        Shape.model_validate_json(text)
    except ValidationError as exc:
        return exc
    raise AssertionError("expected invalid JSON")


class BrokenToolCallLLM(FakeLLM):
    """First reply: function_calling arguments LangChain couldn't parse; then a good one."""

    def with_structured_output(self, schema, *, method, include_raw):
        fake = self

        class Runnable:
            def invoke(self, messages):
                fake.calls.append(messages)
                if len(fake.calls) == 1:
                    raw = AIMessage(content="", invalid_tool_calls=[
                        {"name": "ExplanationOutput", "args": '{"summary": "A 72', "id": "1",
                         "error": "bad json", "type": "invalid_tool_call"}])
                    return {"raw": raw, "parsed": None, "parsing_error": ValueError("bad")}
                out = good_explanation()
                return {"raw": AIMessage(content=out.model_dump_json()), "parsed": out,
                        "parsing_error": None}

        return Runnable()


INFO = {"provider": "openai_compatible", "model": "m", "base_url_host": "127.0.0.1"}


@pytest.mark.parametrize("fixed, category, calls", [(False, "error", 1), (True, None, 2)])
def test_o7_json_schema_validation_error(monkeypatch, fixed, category, calls):
    monkeypatch.setattr(settings, "ai_repair_invalid_json", fixed)
    llm = FakeLLM(_validation_error('{"summary": "A 72'), good_explanation())
    out = structured.extract_with_stats(ExplanationOutput, [], model=llm, info=INFO)
    assert len(llm.calls) == calls
    if fixed:
        assert out.result == good_explanation() and out.stats.attempts == 2
        assert llm.calls[1][-2].content == '{"summary": "A 72'  # the model sees its own reply
        assert "ValidationError" in llm.calls[1][-1].content
    else:
        assert out.result.category == category


@pytest.mark.parametrize("fixed, category, calls", [(False, "blocked", 1), (True, None, 2)])
def test_o7_function_calling_broken_arguments(monkeypatch, fixed, category, calls):
    monkeypatch.setattr(settings, "ai_repair_invalid_json", fixed)
    structured._working_method[tuple(INFO.values())] = "function_calling"
    llm = BrokenToolCallLLM()
    out = structured.extract_with_stats(ExplanationOutput, [], model=llm, info=INFO)
    assert len(llm.calls) == calls
    if fixed:
        assert out.result == good_explanation()
        assert llm.calls[1][-2].content == '{"summary": "A 72'
    else:
        assert out.result.category == category


def test_o7_broken_json_twice_is_invalid_output(monkeypatch):
    monkeypatch.setattr(settings, "ai_repair_invalid_json", True)
    llm = FakeLLM(_validation_error("{"), _validation_error("{"))
    out = structured.extract_with_stats(ExplanationOutput, [], model=llm, info=INFO)
    assert out.result.category == "invalid_output" and len(llm.calls) == 2


def test_o7_a_real_block_is_still_blocked(monkeypatch):
    monkeypatch.setattr(settings, "ai_repair_invalid_json", True)
    raw = AIMessage(content="", response_metadata={"finish_reason": "content_filter"})
    assert structured._blocked(raw) and structured._blocked(None)
