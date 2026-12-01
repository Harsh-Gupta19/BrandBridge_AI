"""hpc/profiling/spans.py + report.py: nesting, self time, roll-up, disabled cost, ms format,
SQL counting (SQLite engine only; DATABASE_URL stays dead, Rule A), and the SYNTHETIC demo."""

from __future__ import annotations

import csv
import json
import os
import time
import timeit
from pathlib import Path

import pytest

from hpc.profiling import report, spans
from hpc.profiling.spans import (
    count_rows,
    encode_call,
    format_duration,
    llm_attempt,
    mark_idle,
    span,
    spanned,
)

DISABLED_LIMIT_S = 5e-6


@pytest.fixture
def timers(tmp_path):
    """Timers on, writing into tmp_path; off again afterwards."""
    rid = spans.new_run_id("test")
    spans.configure(enabled=True, out_dir=tmp_path, run_id=rid, profile_span=None)
    yield rid, tmp_path
    spans.configure(enabled=False)
    os.environ.pop("PIPELINE_RUN_ID", None)
    os.environ.pop("PIPELINE_RUN_PID", None)


def _spans(tmp_path: Path, rid: str) -> dict[str, dict]:
    metas, recs = report.load_run(rid, tmp_path / "spans")
    assert len(metas) == 1
    return {r["span"]: r for r in recs}


def test_rule_a_database_url_is_dead():
    assert os.environ["DATABASE_URL"].endswith("@127.0.0.1:1/bb_t5_dead")


def test_nesting_parent_depth_and_flow(timers):
    rid, tmp = timers
    with span("campaign.generate", campaign="c1"):
        with span("campaign.generate.load_facts"):  # noqa: SIM117 (nesting is under test)
            with span("campaign.generate.load_facts.query"):
                pass
        with span("campaign.generate.score", flow="override_ignored_for_child_only"):
            pass
    got = _spans(tmp, rid)
    assert got["campaign.generate"]["parent"] is None
    assert got["campaign.generate"]["depth"] == 0
    assert got["campaign.generate"]["attrs"] == {"campaign": "c1"}
    assert got["campaign.generate.load_facts"]["parent"] == "campaign.generate"
    q = got["campaign.generate.load_facts.query"]
    assert q["depth"] == 2 and q["parent_id"] == got["campaign.generate.load_facts"]["span_id"]
    assert {r["flow"] for n, r in got.items() if n != "campaign.generate.score"} == {"campaign"}
    assert got["campaign.generate.score"]["flow"] == "override_ignored_for_child_only"
    assert all(r["run_id"] == rid for r in got.values())


def test_self_time_excludes_children(timers):
    rid, tmp = timers
    with span("flow.parent"):
        time.sleep(0.02)
        with span("flow.child"):
            time.sleep(0.05)
    got = _spans(tmp, rid)
    parent, child = got["flow.parent"], got["flow.child"]
    assert child["wall_s"] >= 0.05
    assert parent["wall_s"] >= child["wall_s"] + 0.02
    assert parent["self_s"] == pytest.approx(parent["wall_s"] - child["wall_s"], abs=2e-6)
    assert 0.015 < parent["self_s"] < 0.045
    assert child["self_s"] == child["wall_s"]
    # 6 decimals stored
    assert all(len(str(r["wall_s"]).split(".")[-1]) <= 6 for r in got.values())


def test_helpers_roll_up_to_open_spans_rows_stay_local(timers):
    rid, tmp = timers
    with span("flow.root"):
        with span("flow.llm"):
            llm_attempt("fake", 1, 1850.0, "timeout")
            llm_attempt("fake", 2, 1850.0, "ok")
            mark_idle(0.5)
            count_rows(3)
        with span("flow.enc"):
            encode_call(32, 10.0)
            encode_call(8, 2.5)
            count_rows(40)
    got = _spans(tmp, rid)
    root = got["flow.root"]
    assert (root["llm_n"], root["llm_ms"]) == (2, 3700.0)
    assert root["llm"] == {"fake:timeout": 1, "fake:ok": 1, "retries": 1}
    assert (root["enc_n"], root["enc_texts"], root["enc_ms"]) == (2, 40, 12.5)
    assert root["idle_s"] == 0.5
    assert root["rows"] == 0  # rows are not rolled up
    assert got["flow.llm"]["rows"] == 3 and got["flow.enc"]["rows"] == 40
    assert got["flow.enc"]["llm_n"] == 0


def test_sqlalchemy_listener_counts_every_open_span(timers):
    sa = pytest.importorskip("sqlalchemy")
    rid, tmp = timers
    engine = sa.create_engine("sqlite://")
    with span("flow.root"):  # noqa: SIM117
        with engine.begin() as conn:
            conn.execute(sa.text("CREATE TABLE t (x INTEGER)"))
            with span("flow.insert"):
                conn.execute(sa.text("INSERT INTO t VALUES (:x)"), [{"x": i} for i in range(5)])
                conn.execute(sa.text("SELECT count(*) FROM t")).scalar_one()
    engine.dispose()
    with engine.connect() as conn:  # outside any span: not counted, no error
        conn.execute(sa.text("SELECT 1"))
    got = _spans(tmp, rid)
    assert got["flow.insert"]["sql_n"] == 2  # executemany counts once
    assert got["flow.root"]["sql_n"] >= 3  # CREATE + the two inner statements
    assert got["flow.root"]["sql_ms"] >= got["flow.insert"]["sql_ms"] > 0


def test_spanned_decorator_and_async(timers):
    import asyncio

    rid, tmp = timers

    @spanned("flow.sync_fn", kind="sync")
    def add(a, b):
        return a + b

    @spanned("flow.async_fn")
    async def twice(x):
        await asyncio.sleep(0)
        return 2 * x

    assert add(2, 3) == 5
    assert asyncio.run(twice(4)) == 8
    got = _spans(tmp, rid)
    assert got["flow.sync_fn"]["attrs"] == {"kind": "sync"}
    assert "flow.async_fn" in got


def test_exception_is_recorded_and_reraised(timers):
    rid, tmp = timers
    with pytest.raises(ValueError), span("flow.fails"):
        raise ValueError("boom")
    assert _spans(tmp, rid)["flow.fails"]["attrs"]["error"] == "ValueError"


def test_child_process_file_name(timers, monkeypatch):
    rid, _tmp = timers
    monkeypatch.setenv("PIPELINE_RUN_PID", "1")  # pretend another process owns the run
    assert spans.spans_path().name == f"{rid}.{os.getpid()}.jsonl"
    monkeypatch.setenv("PIPELINE_RUN_PID", str(os.getpid()))
    assert spans.spans_path().name == f"{rid}.jsonl"


def test_meta_records_clock_resolution(timers):
    rid, tmp = timers
    with span("flow.x"):
        pass
    meta = json.loads((tmp / "spans" / f"{rid}.jsonl").read_text().splitlines()[0])
    assert meta["type"] == "meta"
    assert meta["process_time_resolution_s"] == time.get_clock_info("process_time").resolution
    tick = meta["process_time_tick_measured_s"]
    assert meta["cpu_low_precision"] == (meta["process_time_resolution_s"] > 1e-3
                                         or (tick is not None and tick > 1e-3))
    assert len(meta["env_lock_hash"]) == 64


def _per_span_disabled_cost() -> float:
    def body():
        with span("flow.off", a=1):
            pass
    return min(timeit.repeat(body, number=20000, repeat=5)) / 20000


def test_disabled_cost_under_5_us(tmp_path):
    spans.configure(enabled=False)
    cost = _per_span_disabled_cost()
    assert cost < DISABLED_LIMIT_S, f"disabled span costs {cost * 1e6:.3f} us"

    @spanned("flow.off_fn")
    def f():
        return 1

    raw = min(timeit.repeat(lambda: 1, number=20000, repeat=5)) / 20000
    wrapped = min(timeit.repeat(f, number=20000, repeat=5)) / 20000
    assert wrapped - raw < DISABLED_LIMIT_S
    assert not list(tmp_path.rglob("*.jsonl"))  # disabled writes nothing


def test_disabled_helpers_are_noops():
    spans.configure(enabled=False)
    count_rows(5)
    llm_attempt("fake", 1, 1.0, "ok")
    encode_call(1, 1.0)
    mark_idle(1.0)
    assert span("x") is span("y")  # shared no-op object
    assert spans.current().set(a=1) is None


@pytest.mark.parametrize(("seconds", "text"), [
    (0.00235, "2.35 ms"), (0.000001, "0.00 ms"), (0.0123456, "12.35 ms"),
    (0.999, "999.00 ms"), (1.0, "1.00 s"), (1.85, "1.85 s"), (75.4321, "75.43 s"),
    (None, "-"),
])
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text


def test_rollup_and_percentiles():
    recs = [
        {"span": "f.a", "flow": "f", "wall_s": w, "self_s": w / 2, "cpu_s": 0.0, "sql_n": 1,
         "sql_ms": 1.0, "llm_n": 0, "llm_ms": 0.0, "enc_n": 0, "enc_ms": 0.0, "idle_s": 0.0,
         "rows": 2} for w in (1.0, 2.0, 3.0, 4.0)
    ]
    (row,) = report.rollup(recs)
    assert (row["calls"], row["wall_s"], row["self_s"], row["sql_n"], row["rows"]) == \
        (4, 10.0, 5.0, 4, 8)
    assert row["p50_s"] == 2.5
    assert row["p95_s"] == pytest.approx(3.85)
    assert report.percentile([], 50) is None
    assert report.percentile([7.0], 95) == 7.0


def test_results_csv_refuses_wrong_header(tmp_path):
    bad = tmp_path / "results.csv"
    bad.write_text("a,b\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        report.append_results(bad, [])


def test_synthetic_demo_tree_csv_and_waterfall(tmp_path):
    pytest.importorskip("sqlalchemy")
    pytest.importorskip("matplotlib")
    from hpc.profiling import demo_synthetic

    rid = demo_synthetic.run(tmp_path)
    spans.configure(enabled=False)
    try:
        metas, recs = report.load_run(rid, tmp_path / "spans")
        names = [r["span"] for r in recs]
        assert names[0] == "campaign.synthetic" and len(recs) == 8
        root = recs[0]
        assert root["llm_n"] == 3 and root["enc_n"] == 2 and root["idle_s"] == 0.01
        assert root["sql_n"] == 3  # SELECT, DELETE, UPDATE (BEGIN/COMMIT are not cursor calls)
        tree = report.format_tree(recs, cpu_low_precision=True)
        assert "`- campaign.explain" in tree and " ms" in tree and "cpu*" in tree

        results = tmp_path / "results.csv"
        rows = report.c1_rows(rid, metas, recs, item="P2_synthetic_demo", flags="synthetic")
        report.append_results(results, rows)
        with results.open(encoding="utf-8") as fh:
            got = list(csv.DictReader(fh))
        assert list(got[0]) == report.C1_HEADER
        assert got[0]["run_id"] == rid and got[0]["item"] == "P2_synthetic_demo"
        assert float(got[0]["wall_s"]) == pytest.approx(root["wall_s"], abs=1e-6)
        assert "synthetic" in got[0]["flags"]

        png = report.waterfall(recs, "campaign", tmp_path / "w.png", meta=metas[0],
                               label="SYNTHETIC")
        assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    finally:
        os.environ.pop("PIPELINE_RUN_ID", None)
        os.environ.pop("PIPELINE_RUN_PID", None)
