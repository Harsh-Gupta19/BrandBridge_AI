"""HPC Topic 2 P1: the step profiler (app/observability/steps.py) and its middleware."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import timeit
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.observability import steps
from app.observability.asgi import StepTraceMiddleware


@pytest.fixture
def profiling(tmp_path):
    """Profiling on, traces in a temporary folder; restored afterwards."""
    before_enabled, before_dir = steps.enabled(), steps.trace_dir()
    steps.configure(enabled=True, trace_dir=tmp_path)
    yield tmp_path
    steps.configure(enabled=before_enabled, trace_dir=before_dir)


@pytest.fixture
def profiling_off(tmp_path):
    before_enabled, before_dir = steps.enabled(), steps.trace_dir()
    steps.configure(enabled=False, trace_dir=tmp_path)
    yield tmp_path
    steps.configure(enabled=before_enabled, trace_dir=before_dir)


def traces() -> list[dict]:
    path = steps.trace_file()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def by_name(record: dict) -> dict[str, dict]:
    return {s["name"]: s for s in record["steps"]}


def test_nested_steps_form_a_tree(profiling):
    with steps.trace("test.request") as found:
        with steps.step("outer", provider="mock"):
            with steps.step("inner") as inner:
                inner.set(rows=3)
            with steps.step("sibling"):
                pass
    [record] = traces()
    assert record["trace_id"] == found.trace_id and record["path"] == "test.request"
    s = by_name(record)
    assert s["outer"]["parent"] is None and s["outer"]["depth"] == 0
    assert s["inner"]["parent"] == s["outer"]["id"] and s["inner"]["depth"] == 1
    assert s["sibling"]["parent"] == s["outer"]["id"]
    assert s["outer"]["attrs"] == {"provider": "mock"} and s["inner"]["attrs"] == {"rows": 3}
    # ordered by start time, offsets inside the trace
    assert [x["name"] for x in record["steps"]] == ["outer", "inner", "sibling"]
    assert 0 <= s["outer"]["start_ms"] <= s["inner"]["start_ms"]
    assert record["total_wall_ms"] >= s["outer"]["wall_ms"]


def test_step_without_trace_is_its_own_trace(profiling):
    with steps.step("script.step"):
        with steps.step("script.child"):
            pass
    [record] = traces()
    assert record["path"] == "script.step"
    assert by_name(record)["script.child"]["depth"] == 1


def test_waiting_shows_as_wall_much_larger_than_cpu(profiling):
    with steps.step("sleepy"):
        time.sleep(0.05)
    sleepy = by_name(traces()[0])["sleepy"]
    assert sleepy["wall_ms"] >= 45
    assert sleepy["cpu_ms"] < sleepy["wall_ms"] / 5


def test_exception_is_recorded_and_reraised(profiling):
    with pytest.raises(ValueError):
        with steps.trace("test.error"):
            with steps.step("boom"):
                raise ValueError("no")
    [record] = traces()
    assert by_name(record)["boom"]["attrs"]["error"] == "ValueError"
    assert record["attrs"]["error"] == "ValueError"


def test_pool_workers_join_the_trace_with_in_context(profiling):
    def work(i: int) -> str:
        with steps.step(f"worker[{i}]"):
            time.sleep(0.01)
        return threading.current_thread().name

    with steps.trace("test.pool"):
        with steps.step("fan_out"):
            with ThreadPoolExecutor(max_workers=4) as pool:
                # in_context is called here, in the submitting thread: it copies *this* context
                futures = [pool.submit(steps.in_context(work), i) for i in range(4)]
                names = [f.result() for f in futures]
    [record] = traces()
    s = by_name(record)
    for i in range(4):
        assert s[f"worker[{i}]"]["parent"] == s["fan_out"]["id"]
        assert s[f"worker[{i}]"]["depth"] == 1
    assert {s[f"worker[{i}]"]["thread"] for i in range(4)} == set(names)
    assert len({x["id"] for x in record["steps"]}) == 5  # ids are unique across threads


def test_pool_without_in_context_does_not_leak_into_the_trace(profiling):
    with steps.trace("test.pool_plain"):
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(lambda: steps.step("orphan").__enter__().__exit__(None, None, None)) \
                .result()
    records = traces()
    request = next(r for r in records if r["path"] == "test.pool_plain")
    assert request["steps"] == []  # the orphan became its own trace instead
    assert any(r["path"] == "orphan" for r in records)


def test_timed_step_decorator_sync_and_async(profiling):
    @steps.timed_step("deco.sync", kind="sync")
    def add(a, b):
        return a + b

    @steps.timed_step("deco.async")
    async def double(x):
        return 2 * x

    with steps.trace("test.deco"):
        assert add(1, 2) == 3
        assert asyncio.run(double(4)) == 8
    s = by_name(traces()[0])
    assert s["deco.sync"]["attrs"] == {"kind": "sync"}
    assert "deco.async" in s


def test_annotate_count_and_set_path(profiling):
    with steps.trace("test.counts") as found:
        steps.set_path("chain.explain_match_v1")
        with steps.step("db"):
            steps.annotate(rows=7)
            steps.count("db_round_trips")
            steps.count("db_round_trips", 2)
        assert steps.current_trace_id() == found.trace_id
    [record] = traces()
    assert record["path"] == "chain.explain_match_v1"
    assert record["totals"] == {"db_round_trips": 3}
    assert by_name(record)["db"]["attrs"] == {"rows": 7}


def test_record_fields(profiling):
    with steps.step("fields"):
        pass
    record = traces()[0]
    assert {"trace_id", "path", "started_at", "total_wall_ms", "process_cpu_ms", "rss_source",
            "attrs", "totals", "steps"} <= record.keys()
    assert {"id", "parent", "depth", "name", "start_ms", "wall_ms", "cpu_ms", "rss_delta_kb",
            "thread", "attrs"} <= record["steps"][0].keys()


def test_off_mode_records_nothing(profiling_off):
    with steps.trace("off") as found:
        with steps.step("x") as s:
            s.set(a=1)
            steps.annotate(b=2)
            steps.count("db_round_trips")
    assert found is None and s is steps.NOOP
    assert steps.current_trace_id() is None
    assert steps.in_context(len) is len
    assert not steps.trace_file().exists()


def test_off_mode_overhead_is_below_two_microseconds(profiling_off):
    def instrumented():
        with steps.step("rag.encode_question", model="e5"):
            pass

    number = 200_000
    best = min(timeit.repeat(instrumented, number=number, repeat=5)) / number
    empty = min(timeit.repeat(lambda: None, number=number, repeat=5)) / number
    assert best - empty < 2e-6, f"{(best - empty) * 1e9:.0f} ns per step"


def test_sink_failure_never_breaks_the_caller(profiling, tmp_path):
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x")
    steps.configure(trace_dir=blocker)  # mkdir under a file fails
    with steps.step("still_works"):
        pass  # no exception


# ---- middleware -----------------------------------------------------------------------------


def make_app() -> FastAPI:
    app = FastAPI()

    @app.get("/items/{item_id}")
    def item(item_id: str) -> dict:  # sync: runs on the threadpool
        with steps.step("route.work", item=item_id):
            with steps.step("route.db"):
                steps.count("db_round_trips")
        return {"id": item_id}

    app.add_middleware(StepTraceMiddleware)
    return app


def test_middleware_traces_a_sync_route_and_sets_the_header(profiling):
    response = TestClient(make_app()).get("/items/42")
    assert response.status_code == 200
    [record] = traces()
    assert response.headers[steps.TRACE_HEADER] == record["trace_id"]
    assert record["path"] == "GET /items/{item_id}"  # the template, not the id
    assert record["attrs"] == {"kind": "http", "status": 200}
    assert record["totals"] == {"db_round_trips": 1}
    s = by_name(record)
    assert s["route.db"]["parent"] == s["route.work"]["id"]
    assert s["route.work"]["thread"] != threading.current_thread().name


def test_middleware_off_adds_no_header(profiling_off):
    response = TestClient(make_app()).get("/items/42")
    assert steps.TRACE_HEADER not in response.headers
    assert not steps.trace_file().exists()
