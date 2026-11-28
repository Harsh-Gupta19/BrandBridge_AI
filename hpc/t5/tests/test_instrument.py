"""hpc/t5/instrument.py: every target exists, wrappers record the right counters, restore() puts
the originals back, and with timers off nothing changes. No database (Rule A).

Needs the app's dependencies (backend/.venv); skipped in hpc/t5/.venv.
"""

import importlib
import sys
from pathlib import Path

import pytest

pytest.importorskip("pydantic_settings")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import instrument  # noqa: E402

from hpc.profiling import spans  # noqa: E402


@pytest.fixture
def timers(tmp_path):
    spans.configure(enabled=True, out_dir=tmp_path, run_id="instr-test")
    yield tmp_path
    instrument.restore()
    spans.configure(enabled=False)


def _records(tmp_path):
    spans.flush()
    import json

    path = tmp_path / "spans" / "instr-test.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines() if '"type": "span"' in x]


def test_apply_does_nothing_without_pipeline_timers(monkeypatch):
    monkeypatch.delenv("PIPELINE_TIMERS", raising=False)
    assert instrument.apply().wrapped == []


def test_every_target_resolves_and_restore_puts_originals_back():
    from app.services.discovery import DiscoveryService

    before = DiscoveryService.__dict__["generate_both"]
    applied = instrument.apply(force=True)
    try:
        assert applied.missing == []
        assert len(applied.wrapped) == len(instrument.TARGETS)
        assert DiscoveryService.__dict__["generate_both"].__t5_wrapped__ is before
        assert len(instrument.apply(force=True).wrapped) == len(instrument.TARGETS)  # idempotent
    finally:
        instrument.restore()
    assert DiscoveryService.__dict__["generate_both"] is before
    cli = importlib.import_module("scripts.discovery")
    assert cli.COMMANDS["generate-all"] is cli.generate_all


def test_span_names_follow_flow_map():
    names = {t.name for t in instrument.TARGETS if isinstance(t.name, str) and t.name}
    for expected in ("campaign.create", "campaign.confirm", "match.generate", "match.write",
                     "worker.models", "worker.predict", "search.rebuild", "search.split",
                     "ingest.extract", "ingest.chunk", "ingest.embed", "ingest.write"):
        assert expected in names


def test_disabled_wrappers_pass_through(timers):
    instrument.apply(force=True)
    spans.configure(enabled=False)
    from app.services import knowledge

    assert knowledge.chunk.__t5_wrapped__ is not None
    assert knowledge.chunk.__wrapped__.__name__ == "chunk"


def test_counter_encode_and_llm_wrappers(timers):
    calls = []

    def write(self, *, scores):
        calls.append(len(scores))

    def encode(self, texts):
        return [0.0] * len(texts)

    class Result:
        ok, failure = False, "timeout"

    def once(schema, messages, model, info):
        return Result()

    t_rows = instrument.Target("x", "W.write", "counter", rows=instrument._len(99, "scores"))
    t_enc = instrument.Target("x", "E.encode", "encode")
    t_llm = instrument.Target("x", "_once", "llm")
    w_write, w_enc = instrument._wrap(write, t_rows), instrument._wrap(encode, t_enc)
    w_once = instrument._wrap(once, t_llm)
    with spans.span("stage"):
        w_write(None, scores=[1, 2, 3])
        w_enc(None, ["a", "b"])
        w_once(None, [], object(), {"provider": "fake"})
        w_once(None, [], None, {"provider": "fake"})  # unconfigured: not an attempt
    (rec,) = [r for r in _records(timers) if r["span"] == "stage"]
    assert calls == [3] and rec["rows"] == 3
    assert rec["enc_n"] == 1 and rec["enc_texts"] == 2
    assert rec["llm_n"] == 1 and rec["llm"] == {"fake:timeout": 1}


def test_route_decision_attr_and_dynamic_signup_name():
    class Route:
        name, calls_llm = "none", False

    assert instrument._route_attrs((None, None, Route()), {}) == {
        "route": "none", "decision": "template"}
    assert instrument._signup((), {"roles": ["CREATOR"]}) == "creator.signup"
    assert instrument._signup((), {"roles": ["BRAND"]}) == "brand.signup"


def test_in_code_shim_is_a_shared_noop_when_disabled():
    from app.core import profiling

    spans.configure(enabled=False)
    assert profiling.span("match.score") is profiling.span("match.rules")  # no allocation
    with profiling.span("match.score"):
        pass


def test_idle_wrapper_marks_sleep(timers):
    class Deps:
        def __init__(self):
            self.slept = []
            self.sleep = self.slept.append

    def watch(args, deps):
        deps.sleep(2.5)
        return "done"

    deps = Deps()
    w = instrument._wrap(watch, instrument.Target("x", "watch", "idle", "worker.watch"))
    assert w(None, deps) == "done" and deps.slept == [2.5]
    (rec,) = [r for r in _records(timers) if r["span"] == "worker.watch"]
    assert rec["idle_s"] == 2.5
    assert deps.sleep == deps.slept.append  # restored
