"""Repeatable in-process scenarios for the step profiler (HPC Topic 2, P6 baseline; P9 before /
after). Runs the app's real LLM code paths against the mock LLM, with profiling on, and writes
the traces for ``report.py``:

- ``rag``      KnowledgeAnswerService.answer (real routing, cache, prompt, LLM call, grounding)
               with a fixed retriever (no DB);
- ``chain``    the explain chain (render prompt → client init → attempts, with the
               Gemini → Groq fallback), no DB;
- ``chain_flaky`` the same with a share of primary-provider timeouts (``--timeout-rate``),
               so the fallback path and its cost show up in the p95;
- ``chain_broken_json`` the same with a share of broken-JSON primary replies
               (``--broken-rate``): the P5 finding G1, fixed by O7;
- ``graph``    the LangGraph campaign-match start with N candidates, each explained by the
               real explain chain (DB nodes faked).

The database parts are fixed fakes on purpose: these scenarios measure the LLM paths and our
code around them. Real DB timings come from the local API run (``bench.py --target api``).

    backend/.venv/bin/python hpc/t2/scenarios.py --label baseline-mock --runs 20
    backend/.venv/bin/python hpc/t2/scenarios.py --label O2-on --only graph \
        --set ai_parallel_explain_workers=5        # P9: any setting, for one run
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "hpc" / "t2" / "mock_llm"),
                str(ROOT / "hpc" / "t2")]
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://x:x@127.0.0.1:1/x")  # Rule A

from pydantic import SecretStr  # noqa: E402

from app.ai.agents import graph  # noqa: E402
from app.ai.chains.explain_match import explain_match as _explain_match  # noqa: E402
from app.ai.llm import structured  # noqa: E402
from app.ai.prompts import explain_match_v1 as em  # noqa: E402
from app.ai.rag.retrieve import RetrievedChunk  # noqa: E402
from app.ai.rag.scope import BrandScope  # noqa: E402
from app.ai.routing import Route  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.observability import steps  # noqa: E402

DOC = UUID(int=7)
CHUNKS = [
    RetrievedChunk(UUID(int=i + 1), DOC, "Aurum Millet Bar", section, i + 1, i + 1, text,
                   0.03 - i * 0.001, i + 1, 0.9 - i * 0.02, i + 1)
    for i, (section, text) in enumerate([
        ("Overview", "Aurum Millet Bar — Overview: A 40 g bar costs ₹45; a box of 6 costs ₹249. "
                     "Made with ragi and jaggery, no refined sugar."),
        ("Disclosure", "Aurum Millet Bar — Disclosure: Tag @aurumfoods and use #AurumMillet in "
                       "every paid post. Mark the post as a paid partnership."),
        ("Claims", "Aurum Millet Bar — Claims: Do not say it helps weight loss. You may say it "
                   "has 6 g of protein per bar."),
        ("Shipping", "Aurum Millet Bar — Shipping: Samples ship within 5 working days to India "
                     "addresses only."),
        ("Content", "Aurum Millet Bar — Content: Show the bar being eaten; natural light; no "
                    "filters on the packaging colours."),
    ])]
QUESTIONS = ["How much does a box of 6 cost?", "What must I tag in a paid post?",
             "Can I say it helps weight loss?", "How long does sample shipping take?",
             "How should I film the product?"]
EVIDENCE = em.MatchEvidence(
    reader="brand", status="eligible",
    scores=em.Scores(overall_pct=72, brand_side_pct=70, creator_side_pct=75),
    campaign=em.CampaignFacts(objective="Awareness", deal_type="Paid",
                              deliverables=["2 x Instagram reel"], content_types=["Reel"],
                              starts_on="1 December 2026", ends_on="31 January 2027"),
    signals=[em.Signal(side="brand", name="Budget fit", value_pct=90),
             em.Signal(side="brand", name="Reach fit", value_pct=70)],
    passed_rules=["Platform", "Budget"],
    price=em.PriceFacts(band="mid", creator_ask_inr=25_000, budget_per_creator_inr=40_000),
    missing=["Engagement (no engagement data)"], computed_on="26 November 2026")


# Every scenario uses synthetic data only (no real creator or brand), so the data router
# (app/ai/routing.py) would send it the "main" route: LLM_*, then LLM_FALLBACK_* once. A chain
# call without a route makes no call at all.
SYNTHETIC = Route("main", "all_synthetic")


def explain_match(evidence, **kwargs):
    return _explain_match(evidence, route=SYNTHETIC, **kwargs)


def start_mock() -> str:
    import server as mock
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(mock.app, host="127.0.0.1", port=0,
                                           log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    return f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/v1"


def configure(base_url: str) -> None:
    for name, value in {
        "llm_provider": "openai_compatible", "llm_base_url": base_url,
        "llm_model": "mock-primary", "llm_api_key": SecretStr("mock-key"),
        "llm_fallback_provider": "openai_compatible", "llm_fallback_base_url": base_url,
        "llm_fallback_model": "mock-fallback", "llm_fallback_api_key": SecretStr("mock-key"),
        "rag_llm_enabled": True, "rag_llm_timeout_seconds": 10,
        "rag_answer_prompt": "v1",  # the prompt every P1–P9 RAG measurement used
    }.items():
        setattr(settings, name, value)


class FixedRetriever:
    def search(self, question, scope, k=None, mode="hybrid"):
        return SimpleNamespace(chunks=list(CHUNKS), mode="hybrid")


class NoLogs:
    def add(self, row):
        pass


def rag(runs: int) -> None:
    from app.ai.llm.provider import get_chat_model
    from app.services.knowledge_answer import KnowledgeAnswerService, TTLCache

    model = get_chat_model(settings.model_copy(update={
        "llm_timeout_seconds": settings.rag_llm_timeout_seconds, "llm_max_retries": 0}))
    db = SimpleNamespace(commit=lambda: None, rollback=lambda: None)
    for i in range(runs):
        service = KnowledgeAnswerService(db, None, chat_model=model, model_label="mock",
                                         cache=TTLCache(60), retriever=FixedRetriever())
        service._logs = NoLogs()
        with steps.trace("rag.answer (mock LLM, fixed retrieval)"):
            service.answer(QUESTIONS[i % len(QUESTIONS)], BrandScope(uuid4()))


def chain(runs: int, path: str = "chain.explain_match_v1 (mock LLM)") -> None:
    for _ in range(runs):
        with steps.trace(path):
            explain_match(EVIDENCE)


def chain_broken_json(runs: int, rate: float) -> None:
    os.environ.update(MOCK_LLM_ERROR="invalid_json", MOCK_LLM_ERROR_MODELS="mock-primary",
                      MOCK_LLM_ERROR_EVERY=str(round(1 / rate)))
    try:
        chain(runs, f"chain.explain_match_v1 ({rate:.0%} broken JSON)")
    finally:
        for key in ("MOCK_LLM_ERROR", "MOCK_LLM_ERROR_MODELS", "MOCK_LLM_ERROR_EVERY"):
            os.environ.pop(key, None)


def chain_flaky(runs: int, rate: float) -> None:
    # every n-th primary call times out: an exact share, not a dice roll (with 20 requests a
    # 20 % random rate can give zero failures, P6 finding)
    os.environ.update(MOCK_LLM_ERROR="timeout", MOCK_LLM_ERROR_MODELS="mock-primary",
                      MOCK_LLM_ERROR_EVERY=str(round(1 / rate)), MOCK_LLM_TIMEOUT_SLEEP_S="30")
    try:
        chain(runs, f"chain.explain_match_v1 ({rate:.0%} primary timeouts)")
    finally:
        for key in ("MOCK_LLM_ERROR", "MOCK_LLM_ERROR_MODELS", "MOCK_LLM_ERROR_EVERY"):
            os.environ.pop(key, None)


def chain_cold_method(runs: int, rtt_ms: float) -> None:
    """O4: every run starts like a new process (no remembered structured-output method) against
    a primary that rejects json_schema, as Groq's older models do. Its rejection takes
    ``rtt_ms`` (a provider's round trip). "auto" pays that probe once per process; a fixed
    method does not."""
    os.environ.update(MOCK_LLM_ERROR="reject_json_schema", MOCK_LLM_ERROR_MODELS="mock-primary",
                      MOCK_LLM_ERROR_LATENCY_MS=str(rtt_ms))
    try:
        for _ in range(runs):
            structured._working_method.clear()  # a fresh worker, job or container
            with steps.trace(f"chain.explain_match_v1 (cold, json_schema rejected, "
                             f"{rtt_ms:.0f} ms RTT)"):
                explain_match(EVIDENCE)
    finally:
        for key in ("MOCK_LLM_ERROR", "MOCK_LLM_ERROR_MODELS", "MOCK_LLM_ERROR_LATENCY_MS"):
            os.environ.pop(key, None)


BRIEF = ("Launch campaign for the Aurum Millet Bar in Mumbai and Pune, December to January. "
         "Budget 2 to 3 lakh rupees in total. We want Instagram reels and stories from food "
         "and fitness creators with 20,000 to 200,000 followers, audience aged 18 to 34. "
         "Key message: 6 g of protein per bar, no added sugar. No weight-loss claims.")


def brief(runs: int, path: str = "chain.campaign_parser_v1 (mock LLM)") -> None:
    from app.ai.chains.campaign_parser import parse_campaign_brief

    for _ in range(runs):
        with steps.trace(path):
            parse_campaign_brief(BRIEF, platforms=["INSTAGRAM"],
                                 deliverables=["INSTAGRAM_REEL", "INSTAGRAM_STORY"],
                                 category_ids=["food", "fitness"], route=SYNTHETIC)


def brief_runaway(runs: int, every: int) -> None:
    """O5: every n-th primary reply of the brief parser never ends (runs to max_tokens), like
    the second brief prompt on Kaggle (run 4: 23 of 25 guided replies hit 1,200 tokens)."""
    os.environ.update(MOCK_LLM_ERROR="runaway", MOCK_LLM_ERROR_MODELS="mock-primary",
                      MOCK_LLM_ERROR_EVERY=str(every))
    try:
        brief(runs, f"chain.campaign_parser_v1 (1 in {every} replies runs away)")
    finally:
        for key in ("MOCK_LLM_ERROR", "MOCK_LLM_ERROR_MODELS", "MOCK_LLM_ERROR_EVERY"):
            os.environ.pop(key, None)


def graph_start(runs: int, candidates: int) -> None:
    ids = [str(uuid4()) for _ in range(candidates)]

    class Deps:
        top_n = candidates

        def campaign_brief(self, c):
            return "Launch a millet snack.", True

        def ranking(self, c, n):
            return [SimpleNamespace(creator_id=x, creator_name="x", rank=r, status="eligible")
                    for r, x in enumerate(ids, 1)], 0

        def shortlist(self, c, chosen):
            return []

        def match_detail(self, c, creator):
            return SimpleNamespace(evidence=[], match_score_id=None,
                                   components={"brand": [], "creator": []},
                                   brand_side_score=0.8, creator_side_score=0.7,
                                   reciprocal_score=0.75)

        explain_workers = settings.ai_parallel_explain_workers  # P9 O2

        def explain(self, c, creator):
            run = explain_match(EVIDENCE)
            return {"summary": run.output.summary if run.ok else "", "source": "ai"}

        def explain_many(self, c, creators, workers):
            # like MatchExplanationService.explain_many: the model calls overlapped, in order
            from app.ai.parallel import ordered_map, unwrap

            def one(pair):
                i, creator = pair
                with steps.step(f"graph.generate_explanation.item[{i}]"):
                    return self.explain(c, creator)

            return [unwrap(r) for r in ordered_map(one, list(enumerate(creators)),
                                                   workers=workers)]

        def guideline_chunk_ids(self, c):
            return []

        def draft_proposal(self, c, creator):
            return None

    for _ in range(runs):
        state = {"request_id": str(uuid4()), "actor_user_id": str(uuid4()),
                 "active_role": "BRAND", "campaign_id": str(uuid4()),
                 "approval_status": "pending", "errors": []}
        with steps.trace(f"graph.start ({candidates} candidates, mock LLM)"):
            graph.start(Deps(), state)


def summarise(out: Path, item: str, setting: str) -> list[dict]:
    """One results.csv row per scenario path (target ``inproc``): end-to-end p50 / p95 / p99,
    and ``errors`` = requests where a chain run never got an ``ok`` model reply (template or
    failure). TTFT is the median of the first streamed attempt."""
    import json
    from datetime import UTC, datetime

    import bench

    by_path: dict[str, list[dict]] = {}
    for file in sorted(out.glob("steps-*.jsonl")):
        for line in file.read_text().splitlines():
            record = json.loads(line)
            by_path.setdefault(record["path"], []).append(record)
    rows = []
    for path, records in by_path.items():
        walls, ttfts, ok = [], [], 0
        for record in records:
            walls.append(record["total_wall_ms"])
            attempts = [s for s in record["steps"] if ".attempt[" in s["name"]]
            runs = sum(1 for s in record["steps"] if s["name"] == "chain.render_prompt")
            needed = max(runs, 1 if attempts else 0)
            ok += sum(1 for s in attempts if s["attrs"].get("outcome") == "ok") >= needed
            first = next((s["attrs"].get("ttft_ms") for s in attempts), None)
            if first is not None:
                ttfts.append(first)

        def r(values, q):
            value = bench.percentile(values, q)
            return "" if value is None else round(value, 1)

        rows.append({"item": item, "setting": f"{setting} | {path}", "target": "inproc",
                     "concurrency": 1, "n": len(records), "ok": ok,
                     "errors": len(records) - ok, "p50": r(walls, 50), "p95": r(walls, 95),
                     "p99": r(walls, 99), "ttft_p50": r(ttfts, 50), "ttft_p95": r(ttfts, 95),
                     "tpot_ms": "", "tok_s": "", "req_s": "", "git_sha": bench.git_sha(),
                     "timestamp": datetime.now(UTC).isoformat(timespec="seconds")})
    return rows


def apply_setting(item: str) -> None:
    """``name=value`` onto ``settings``, cast to the setting's type (bool: 1 / true / on)."""
    name, _, value = item.partition("=")
    current = getattr(settings, name)  # AttributeError: no such setting
    kind = type(current)
    cast = (value.lower() in ("1", "true", "on", "yes")) if kind is bool else kind(value)
    setattr(settings, name, cast)


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--label", default="baseline-mock")
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--graph-runs", type=int, default=5)
    parser.add_argument("--candidates", type=int, default=5)
    parser.add_argument("--timeout-rate", type=float, default=0.2)
    parser.add_argument("--chain-timeout", type=float, default=2.0,
                        help="AI_CHAIN_TIMEOUT_SECONDS for the run (the app default is 8)")
    parser.add_argument("--ttft-ms", default="300")
    parser.add_argument("--token-ms", default="25")
    parser.add_argument("--broken-rate", type=float, default=0.2)
    parser.add_argument("--only", default="rag,chain,chain_flaky,graph",
                        help="also: chain_broken_json, chain_cold_method, brief, "
                             "brief_runaway")
    parser.add_argument("--runaway-every", type=int, default=5,
                        help="brief_runaway: every n-th primary reply runs to max_tokens")
    parser.add_argument("--reject-rtt-ms", type=float, default=300,
                        help="chain_cold_method: how long the provider takes to reject")
    parser.add_argument("--method", choices=("json_schema", "function_calling"),
                        help="start both mock models on this structured-output method")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                        help="a setting for this run, e.g. ai_client_cache=1 (P9 flags)")
    parser.add_argument("--base-url", help="an already running mock (default: start one)")
    parser.add_argument("--item", help="append one row per scenario to hpc/results.csv "
                                       "under this plan item (e.g. O2)")
    parser.add_argument("--results", type=Path, default=ROOT / "hpc" / "results.csv")
    args = parser.parse_args(argv)

    os.environ.update(MOCK_LLM_TTFT_MS=args.ttft_ms, MOCK_LLM_TOKEN_MS=args.token_ms)
    configure(args.base_url or start_mock())
    settings.ai_chain_timeout_seconds = args.chain_timeout
    settings.ai_chain_max_retries = 0  # SDK retries measured separately (P3)
    for item in args.set:
        apply_setting(item)
    out = ROOT / "hpc" / "t2" / "traces" / args.label
    for old in out.glob("steps-*.jsonl"):
        old.unlink()  # one label = one clean set of traces
    explain_match(EVIDENCE)  # warm-up: the first call pays the library imports (P3 finding)
    structured._working_method.clear()
    if args.method:
        for model in ("mock-primary", "mock-fallback"):
            structured._working_method[("openai_compatible", model, "127.0.0.1")] = args.method
    steps.configure(enabled=True, trace_dir=out)
    started = time.perf_counter()
    only = set(args.only.split(","))
    if "rag" in only:
        rag(args.runs)
    if "chain" in only:
        chain(args.runs)
    if "chain_flaky" in only:
        chain_flaky(args.runs, args.timeout_rate)
    if "chain_broken_json" in only:
        chain_broken_json(args.runs, args.broken_rate)
    if "brief" in only:
        brief(args.runs)
    if "brief_runaway" in only:
        brief_runaway(args.runs, args.runaway_every)
    if "chain_cold_method" in only:
        chain_cold_method(args.runs, args.reject_rtt_ms)
    if "graph" in only:
        graph_start(args.graph_runs, args.candidates)
    steps.configure(enabled=False)
    print(f"traces in {out.relative_to(ROOT)} ({time.perf_counter() - started:.0f} s)")
    if args.item:
        import bench

        setting = " ".join(args.set) or "flags off"
        if args.method:
            setting += f" method={args.method}"
        for row in summarise(out, args.item, setting):
            bench.append_row(args.results, row)
            print(f"  {row['setting']}: n={row['n']} ok={row['ok']} p50={row['p50']} "
                  f"p95={row['p95']} ms")
    return out


if __name__ == "__main__":
    main()
