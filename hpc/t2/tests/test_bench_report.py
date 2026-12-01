"""HPC Topic 2 P6: bench.py (load client) and report.py (tables and charts)."""

from __future__ import annotations

import csv
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench  # noqa: E402
import report  # noqa: E402

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


# ---- bench ----------------------------------------------------------------------------------


@pytest.mark.parametrize("values, q, expected", [([1, 2, 3, 4], 50, 2.5), ([5], 95, 5),
                                                 ([1, 2, 3, 4, 5], 100, 5), ([], 50, None)])
def test_percentile(values, q, expected):
    assert bench.percentile(values, q) == expected


def test_refuses_remote_urls_without_the_flag():
    with pytest.raises(SystemExit):
        bench.check_url("https://api.groq.com/openai/v1", allow_remote=False)
    bench.check_url("https://api.groq.com/openai/v1", allow_remote=True)
    bench.check_url("http://127.0.0.1:8001/v1", allow_remote=False)
    bench.check_url("http://localhost:8000", allow_remote=False)


def test_bench_against_the_mock(base_url, tmp_path, monkeypatch):
    for key in [k for k in os.environ if k.startswith("MOCK_LLM_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("MOCK_LLM_TTFT_MS", "100")
    monkeypatch.setenv("MOCK_LLM_TOKEN_MS", "2")
    results = tmp_path / "results.csv"
    rows = bench.main(["--file", str(PROMPTS / "rag_prompts.jsonl"), "--base-url", base_url,
                       "--concurrency", "1,4", "--n", "8", "--warmup", "1", "--item", "T",
                       "--setting", "test", "--results", str(results),
                       "--runs-dir", str(tmp_path / "runs")])
    assert [r["concurrency"] for r in rows] == [1, 4]
    with results.open() as handle:
        saved = list(csv.DictReader(handle))
    assert [s["concurrency"] for s in saved] == ["1", "4"]
    assert list(saved[0]) == bench.FIELDS
    for row in rows:
        assert row["errors"] == 0 and row["ok"] == 8
        assert 90 <= row["ttft_p50"] <= 400
        assert row["p50"] > row["ttft_p50"] and row["tok_s"] > 0 and row["tpot_ms"] > 0
    # 4 at a time finishes the same 8 requests faster: requests per second goes up
    assert rows[1]["req_s"] > rows[0]["req_s"] * 2
    [detail] = list((tmp_path / "runs").glob("T-test-*.jsonl"))
    samples = [json.loads(x) for x in detail.read_text().splitlines()]
    assert len(samples) == 16 and all(s["tokens_out"] for s in samples)


def test_bench_counts_errors(base_url, tmp_path, monkeypatch):
    monkeypatch.setenv("MOCK_LLM_ERROR", "429")
    rows = bench.main(["--file", str(PROMPTS / "chain_prompts.jsonl"), "--base-url", base_url,
                       "--concurrency", "2", "--n", "4", "--warmup", "0",
                       "--results", str(tmp_path / "r.csv"), "--runs-dir", str(tmp_path)])
    assert rows[0]["errors"] == 4 and rows[0]["p50"] == ""


def test_bench_stops_after_a_level_that_mostly_failed(base_url, tmp_path, monkeypatch):
    """Kaggle run of 30 Nov: the chain prompts timed out at every level for two hours."""
    monkeypatch.setenv("MOCK_LLM_ERROR", "500")
    args = ["--file", str(PROMPTS / "chain_prompts.jsonl"), "--base-url", base_url,
            "--concurrency", "1,2,4", "--n", "4", "--warmup", "0",
            "--results", str(tmp_path / "r.csv"), "--runs-dir", str(tmp_path)]
    assert [r["concurrency"] for r in bench.main(args + ["--stop-error-rate", "0.5"])] == [1]
    assert [r["concurrency"] for r in bench.main(args)] == [1, 2, 4]  # off by default


def test_api_target_keeps_the_trace_header(base_url, tmp_path):
    """The api target posts JSON and keeps X-Step-Trace-Id; the mock's /chat/completions is
    used as a stand-in endpoint (no header there, so trace_id is None)."""
    requests = tmp_path / "api.jsonl"
    requests.write_text(json.dumps({"method": "POST", "path": "/chat/completions",
                                    "json": {"model": "m", "messages": [
                                        {"role": "user", "content": "hello"}]}}) + "\n")
    rows = bench.main(["--file", str(requests), "--target", "api", "--base-url", base_url,
                       "--concurrency", "1", "--n", "2", "--warmup", "0",
                       "--results", str(tmp_path / "r.csv"), "--runs-dir", str(tmp_path)])
    assert rows[0]["ok"] == 2 and rows[0]["ttft_p50"] == ""


# ---- report ---------------------------------------------------------------------------------


def step(i, name, start, wall, cpu=0.0, parent=None, depth=0, **attrs):
    return {"id": i, "parent": parent, "depth": depth, "name": name, "start_ms": start,
            "wall_ms": wall, "cpu_ms": cpu, "rss_delta_kb": None, "thread": "t", "attrs": attrs}


def chain_trace(total=1400.0, retry=False):
    steps = [step(1, "chain.build_facts", 0, 100, 5, db_ms=80, db_round_trips=3),
             step(2, "chain.client_init", 100, 50, 50)]
    start = 150
    if retry:
        steps.append(step(3, "chain.attempt[1]", start, 200, 1, outcome="timeout"))
        start += 200
    steps.append(step(4, "chain.attempt[2]" if retry else "chain.attempt[1]", start, 1000, 2,
                      outcome="ok", ttft_ms=300, decode_ms=700))
    steps.append(step(5, "chain.log_write", start + 1000, 40, 10, db_ms=30))
    return {"trace_id": "t", "path": "chain.explain_match_v1", "total_wall_ms": total,
            "steps": steps, "totals": {}}


def test_breakdown_splits_every_millisecond_once():
    parts = report.breakdown(chain_trace())
    assert parts["TTFT"] == 300 and parts["Decode"] == 700
    assert parts["Database"] == 110  # 80 in build_facts + 30 in log_write
    assert parts["Set-up"] == 50
    assert parts["Other"] == pytest.approx(20 + 10 + 210)  # own code + not covered by a step
    assert sum(parts.values()) == pytest.approx(1400)


def test_failed_attempts_are_their_own_category():
    parts = report.breakdown(chain_trace(total=1600, retry=True))
    assert parts["Failed / retried calls"] == 200 and parts["TTFT"] == 300


def test_children_are_not_counted_twice():
    trace = {"path": "p", "total_wall_ms": 1000, "steps": [
        step(1, "rag.llm_call", 0, 1000, 0.1),
        step(2, "llm.attempt[1]", 1, 999, 1, parent=1, depth=1, outcome="ok")]}
    parts = report.breakdown(trace)
    assert parts["LLM, not streamed"] == 999 and sum(parts.values()) == pytest.approx(1000)


def test_report_writes_tables_and_valid_svg(tmp_path):
    traces = tmp_path / "steps-20261128.jsonl"
    rows = [chain_trace(1400 + 10 * i) for i in range(10)] + [chain_trace(1600, retry=True)]
    traces.write_text("".join(json.dumps(r) + "\n" for r in rows))
    out = tmp_path / "plots"
    md = report.main([str(traces), "--label", "test", "--out", str(out)])
    text = md.read_text()
    assert "| `chain.attempt[1]` |" in text and "Where the time goes" in text
    assert "requests: 11" in text
    svgs = sorted(p.name for p in out.glob("*.svg"))
    assert svgs == ["waterfall_test_chain-explain-match-v1_p50.svg",
                    "waterfall_test_chain-explain-match-v1_p95.svg",
                    "where_time_goes_test.svg"]
    for name in svgs:
        ET.parse(out / name)  # well-formed XML
    assert "1.60 s" in (out / "waterfall_test_chain-explain-match-v1_p95.svg").read_text()


def test_item_steps_are_grouped():
    trace = {"path": "graph", "total_wall_ms": 30, "steps": [
        step(1, "graph.generate_explanation", 0, 30),
        *[step(2 + i, f"graph.generate_explanation.item[{i}]", 10 * i, 10, parent=1, depth=1)
          for i in range(3)]]}
    rows = {r["step"]: r for r in report.step_table([trace])}
    assert rows["graph.generate_explanation.item[*]"]["count"] == 3
