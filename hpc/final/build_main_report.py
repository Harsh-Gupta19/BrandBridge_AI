"""The consolidated HPC report: Topic 2 (LLM inference and serving), Topic 7 (reproducible,
containerised training) and Topic 8 (performance engineering of the API) in one document,
with the course concepts each step used, the challenges met, where each change lives in the
code, and the parameters of every stage.

    hpc/t8/.venv/bin/python hpc/t2/pdf_report/build_report.py   # Topic 2 charts -> fig/
    hpc/t8/.venv/bin/python hpc/final/build_main_report.py
    (cd hpc/t8 && node docx/render_docx.js ../final/report_content.json \
        ../final/HPC_Consolidated_Report_Topics_2_7_8.docx)              (Node 22)

Numbers come from hpc/t8/reports/E8/e8_summary.json, hpc/t7/reports/t7_summary.json,
hpc/t8/parameters_ledger.csv and, for Topic 2, hpc/t2/LEARNING_REPORT.md (Kaggle runs 3-4,
P6, P9; also in hpc/results.csv); per-experiment numbers are those of each experiment's report.
The Topic 2 charts live in the git-ignored hpc/t2/pdf_report/fig/, so build them first.
Code excerpts are read from the source files at build time (located by an anchor line), so the
file:line labels match the code that is checked in.
"""

from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
T2, T7, T8 = ROOT / "hpc" / "t2", ROOT / "hpc" / "t7", ROOT / "hpc" / "t8"
OUT = ROOT / "hpc" / "final"
STEPS = [1, 2, 4, 8, 16, 32, 64]
B: list[dict] = []


def ms(v: float) -> str:
    return f"{v / 1000:.2f} s" if v >= 1000 else f"{v:.0f} ms"


def h1(t): B.append({"type": "h1", "text": t})
def h2(t): B.append({"type": "h2", "text": t})
def para(t): B.append({"type": "p", "text": t})
def note(t): B.append({"type": "note", "text": t})
def bullets(items): B.append({"type": "bullets", "items": items})
def tbl(head, rows, widths): B.append({"type": "table", "head": head, "rows": rows,
                                       "widths": widths})


def fig(path: Path, caption: str, width: float = 6.3) -> None:
    """A figure, numbered in document order (any 'Figure N - ' in the caption is replaced)."""
    if not path.exists():
        raise FileNotFoundError(path)
    n = sum(b["type"] == "image" for b in B) + 1
    caption = f"Figure {n} - " + re.sub(r"^Figure \d+ - ", "", caption)
    B.append({"type": "image", "path": str(path), "caption": caption, "width_in": width})


def code(rel: str, anchor: str, n: int, skip: int = 0) -> None:
    """n lines of ROOT/rel starting at the first line containing anchor (+ skip)."""
    lines = (ROOT / rel).read_text().splitlines()
    i = next(k for k, line in enumerate(lines) if anchor in line) + skip
    chunk = lines[i:i + n]
    while chunk and (not chunk[-1].strip() or chunk[-1].strip().startswith("@")):
        chunk.pop()
    pad = min((len(x) - len(x.lstrip()) for x in chunk if x.strip()), default=0)
    B.append({"type": "code", "where": f"{rel}:{i + 1}-{i + len(chunk)}",
              "text": "\n".join(x[pad:] for x in chunk)})


def ledger() -> list[list[str]]:
    """One row per experiment stage from the parameter ledger (every run's captured settings)."""
    flags = [("flag_PERF_SEARCH_CORPUS_CACHE", "E1"), ("flag_PERF_SHARED_ENCODER", "E2"),
             ("flag_PERF_OPPORTUNITIES_BATCH", "E5"), ("flag_PERF_RELEASE_AUTH_CONNECTION", "E4c"),
             ("flag_PERF_EXCL_ONCE", "E8")]
    groups: dict[tuple, list[dict]] = defaultdict(list)
    with (T8 / "parameters_ledger.csv").open() as f:
        for r in csv.DictReader(f):
            if r["shape"] == "smoke":
                continue
            stage = (r["variant"].removesuffix("v2_true").removesuffix("v2_false")
                     .rstrip("_") or "load")
            groups[(r["experiment"], stage, r["shape"])].append(r)
    rows = []
    for (exp, stage, shape), rs in groups.items():
        r = rs[0]
        on = [name for col, name in flags if r.get(col, "").lower() == "true"]
        v2 = sorted({x["flag_MATCHING_V2_ENABLED"].lower() for x in rs}, reverse=True)
        extra = []
        if r["flag_PERF_THREADPOOL_LIMIT"]:
            extra.append(f"threads {float(r['flag_PERF_THREADPOOL_LIMIT']):.0f}")
        if r["flag_MATCHING_SUGGESTIONS_CACHE_SECONDS"]:
            extra.append("suggestion cache off")
        if r["profile"] != "none":
            extra.append(r["profile"])
        if r["pg_stats"].lower() == "true":
            extra.append("pg_stat_statements")
        rows.append([exp, f"{stage} ({shape})", str(len(rs)), r["uvicorn_workers"],
                     r["threadpool_limit"] if not r["flag_PERF_THREADPOOL_LIMIT"]
                     else f"{float(r['flag_PERF_THREADPOOL_LIMIT']):.0f}",
                     "/".join("on" if x.lower() == "true" else "off" for x in v2),
                     ", ".join(on) or "none", f"{r['step_s']} s", "; ".join(extra) or "-"])
    return rows


def topic2() -> None:
    """Topic 2 - LLM inference and serving. Numbers are those of hpc/t2/LEARNING_REPORT.md
    (Kaggle runs 3 and 4, P6, P9) and hpc/results.csv; figures are the Topic 2 PDF report's
    charts (hpc/t2/pdf_report/fig, rebuilt by pdf_report/build_report.py)."""
    f2 = T2 / "pdf_report" / "fig"
    h1("3. Topic 2 - High-performance LLM inference and serving")
    para("Objective: deploy and optimise an open-source LLM using batching, quantisation and "
         "efficient memory management, and evaluate inference latency, throughput and "
         "concurrent-user performance. The app normally calls hosted models (Groq, Gemini), "
         "where the model runs on the provider's GPUs and only the work around the call can "
         "be changed. So the topic has two halves: **our own vLLM server** for the inside of "
         "the model (P8, Kaggle T4), and **the application's serving path** around the model "
         "(P0-P7 profiling, P9 optimisations O1-O7, measured against a mock LLM with realistic "
         "timing).")
    tbl(["Requirement", "What we did", "Result"], [
        ["Deploy an open-source LLM", "vLLM 0.9.2 OpenAI-compatible server on a Tesla T4; "
         "Qwen2.5-1.5B, 3B (fp16) and 7B AWQ (int4); the same bench.py drives the mock, vLLM "
         "and the app", "all three models served; 240/240 chain and 48 x 5 RAG requests "
         "answered per sweep"],
        ["Batching", "continuous batching, 1 -> 32 concurrent requests (A2) vs Hugging Face "
         "one request at a time (A1)", "19.3 -> 102.2 tokens/s for the 3B (5.3x)"],
        ["Quantisation", "7B AWQ int4 vs 3B and 1.5B fp16 (A3)", "int4 fits a bigger model, "
         "but is slower per token on the T4"],
        ["Efficient memory management", "KV-cache size via --gpu-memory-utilization (A5); "
         "prefix caching (A4); token cap per prompt (O5)", "no preemptions even at 0.60; "
         "prefix caching unsupported on the T4; runaway replies capped"],
        ["Latency, throughput, concurrent users", "p50/p95, TTFT, TPOT, tokens/s, answers/s at "
         "1-32 users; USL fit; GPU utilisation; $ per 1,000 answers", "USL peak N* ~30, X_max "
         "~2.5 answers/s; TTFT shows queueing past 16 users"],
        ["Optimise the serving path in the app", "seven flags, each measured before/after "
         "with a correctness check (O1-O7)", "LangGraph start 9.34 -> 1.90 s; cold call "
         "3.5-4.3 -> 1.85 s; outage 9.23 -> 4.42 s"],
    ], [1.5, 2.8, 2.2])

    h2("3.1 Baseline: where the time of an LLM request goes (P1-P7)")
    para("We built our own step timer (nested steps with wall and CPU time, self time per "
         "step so nothing is counted twice) and instrumented the RAG answer, the LangChain "
         "chains and the LangGraph match flow, then ran them against the mock LLM (300 ms "
         "TTFT, 25 ms per token). **Decode is 69-91 % of every path; our own code is under "
         "0.1 %.** pyinstrument and py-spy agreed: in 60 s of load the process did 1.5 s of "
         "work and spent the rest waiting. So the levers are fewer, shorter, overlapped model "
         "calls, and the speed of the model itself.")
    fig(f2 / "fig_where_time_goes.png", "Figure 1 - Where the time goes (baseline, mock "
        "LLM): TTFT, decode and failed calls per path.")
    code("backend/app/observability/steps.py", "def step(name: str", 12)
    para("**Queueing (P6).** With the mock limited to 4 requests at a time, throughput rose 4x "
         "up to 4 users (1.15 req/s) and stayed flat after; p50 went 3.48 -> 13.9 s at 16 "
         "users, all of it in TTFT (0.3 -> 10.7 s) while TPOT stayed at 26 ms. High TTFT with "
         "a short prompt means the server is full. That is the limit batching has to raise.")

    h2("3.2 Batching: continuous batching on vLLM (A1 vs A2)")
    para("**Model first.** Decoding one token reads all weights: 6.2 GB for the 3B in fp16. At "
         "one request at a time Hugging Face and vLLM both need ~39 ms per token (A1 39.8 ms, "
         "A2 39.2 ms), i.e. ~160 GB/s, half the T4's 320 GB/s. **A single stream is "
         "memory-bandwidth-bound, and no engine changes that; batching does, because one pass "
         "over the weights serves every request in the batch.**")
    tbl(["3B fp16, RAG prompts", "c = 1", "4", "8", "16", "32"], [
        ["output tokens / s", "19.3", "59.3", "80.6", "95.5", "**102.2**"],
        ["answers / s", "0.47", "1.45", "1.97", "2.34", "2.50"],
        ["p50 latency", "2.0 s", "2.6 s", "3.8 s", "6.5 s", "12.6 s"],
        ["TTFT p50", "0.46 s", "0.54 s", "0.61 s", "0.98 s", "6.9 s"],
        ["time per output token", "39 ms", "52 ms", "78 ms", "124 ms", "159 ms"],
    ], [1.9, 0.9, 0.9, 0.9, 0.9, 1.0])
    para("**5.3x the throughput for 6x the latency.** Up to 8 users is cheap; past 16 each "
         "extra request mostly waits. **USL fit** on answers/s (R^2 = 0.998): lambda = 0.52, "
         "contention sigma = 0.15 (each step waits for the slowest sequence; prefill and "
         "decode take turns), coherency kappa = 0.001, peak N* = sqrt((1 - sigma) / kappa) ~ "
         "30 users, X_max ~ 2.5 answers/s, matching the measurement at 32. Five points and "
         "three parameters: the fit gives the shape and the peak, not exact constants.")
    fig(f2 / "fig_throughput.png", "Figure 2 - vLLM on one T4: output tokens/s and p50 "
        "latency vs concurrent requests, per model, with the USL fit for the 3B.")
    fig(f2 / "fig_ttft_tpot.png", "Figure 3 - 3B fp16: queueing shows in TTFT, batching in "
        "the time per output token.")
    code("hpc/t2/notebooks/kaggle_helpers.py", "def vllm_cmd(", 28)

    h2("3.3 Efficient memory management: KV cache (A5), prefix caching (A4), token caps (O5)")
    tbl(["--gpu-memory-utilization", "0.60", "0.75", "0.90 (A2)"], [
        ["KV blocks (16 tokens each)", "2,726", "6,703", "10,679"],
        ["vLLM max concurrency at 4,096 tokens", "10.7", "26.2", "41.7"],
        ["tokens / s at 32 users", "112.9", "106.0", "102.2"],
        ["preemptions", "0", "0", "0"],
    ], [2.6, 1.2, 1.2, 1.5])
    para("vLLM's estimate assumes every request fills the 4,096-token window; ours use about "
         "1,000-1,500 tokens, so even at 0.60 all 32 fit with no preemption and no slowdown. "
         "**For our prompts the KV cache is not the limit; compute and bandwidth are,** and "
         "0.60 leaves room for a second model or the embedder on the same GPU.")
    fig(f2 / "fig_a5.png", "Figure 4 - A5: KV blocks and throughput at three GPU-memory "
        "settings (no preemptions).")
    para("**Prefix caching (A4)** would reuse the KV blocks of the shared system prompt, "
         "which is 48-83 % of every prompt (measured with Qwen's own tokenizer, O5). On the "
         "T4 the engine died on the first request: the prefix-prefill Triton kernel does not "
         "compile for compute capability 7.5. It needs an Ampere-class GPU. **O5** caps "
         "max_tokens per prompt at max(p99 x 1.2, what the prompt allows): normal replies are "
         "unchanged, and a runaway reply's p95 falls from 41.9 to 23.5 s.")
    code("backend/app/core/config.py", "def max_tokens_for(", 5)

    h2("3.4 Quantisation and model size (A3)")
    tbl(["Model (RAG prompts)", "tok/s at 1 user", "tok/s at 32", "p50 at 32",
         "GPU busy at 32", "$ / 1,000 answers*"], [
        ["Qwen2.5-1.5B fp16", "40.0", "**210.4**", "9.0 s", "51 %", "**$0.041**"],
        ["Qwen2.5-3B fp16", "19.3", "102.2", "12.6 s", "66 %", "$0.058"],
        ["Qwen2.5-7B AWQ int4", "15.2", "55.8", "29.2 s", "88 %", "$0.134"],
    ], [1.6, 0.9, 0.9, 0.8, 0.9, 1.2])
    para("*AWS g4dn.xlarge (one T4) on demand at $0.526/hour; cost = price x time for 1,000 "
         "answers. **On this GPU quantisation buys memory, not speed:** the 7B in int4 reads "
         "fewer bytes per weight than the 3B in fp16, yet is slower at one user (48 vs 39 ms "
         "per token), because turning int4 back into fp16 costs compute on a GPU that is "
         "already 62-88 % busy. A smaller fp16 model is the cheapest; whether the 7B's "
         "answers are worth 2.3x the cost is a quality question.")
    fig(f2 / "fig_cost.png", "Figure 5 - Cost per 1,000 answers per model at 32 concurrent "
        "users.", 5.5)

    h2("3.5 Structured output on our own server (A2 chain prompts, A7)")
    para("The app's chains ask for JSON that matches a schema. In run 3 vLLM's default "
         "grammar backend could not handle our schemas (maxLength, date formats, $ref) and "
         "fell back to outlines, which built the grammar on the **CPU**: ~90 s per request, "
         "GPU 2-9 % busy, 69 of 240 requests answered. **Classified as CPU-bound, not GPU.** "
         "Switching to llguidance (--guided-decoding-backend guidance) answered 240/240 with "
         "the GPU 51-67 % busy and cost only +4 % per token (40.8 vs 39.2 ms); the sweep's "
         "wall time fell 86 %. A7: guided JSON was valid 29/30 on the first try vs 30/30 when "
         "the schema was only in the prompt; the one failure ran to the 1,200-token limit, "
         "which is why O5's cap matters.")
    fig(f2 / "fig_a7.png", "Figure 6 - A7: guided vs prompt-only JSON on Qwen2.5-3B.", 5.5)

    h2("3.6 Optimising the serving path in the application (P9: O1-O7)")
    para("Each optimisation is a setting, off by default, with tests that compare its output "
         "with the old path; the whole backend suite was run with the flags on. Measured with "
         "scenarios.py (the app's real RAG, chain and LangGraph code against the mock LLM).")
    tbl(["Item and setting", "Technique", "Before", "After"], [
        ["O1 AI_CLIENT_CACHE", "caching + warm-up at startup", "first call 3.5-4.3 s; "
         "client set-up 0.88 ms", "**1.85 s**; 0.10 ms"],
        ["O2 AI_PARALLEL_EXPLAIN_WORKERS", "overlap 5 independent model calls",
         "LangGraph start 9.34 s", "**1.90 s** (4.9x)"],
        ["O3 AI_CHAIN_TOTAL_BUDGET_SECONDS", "one deadline for the chain run",
         "primary outage p95 9.38 s", "**4.43 s**"],
        ["O4 AI_STRUCTURED_MODE", "fixed structured-output method per endpoint",
         "fresh process, 2 calls, p50 2,123 ms", "**1 call, 1,807 ms**"],
        ["O5 AI_MAX_TOKENS_BY_PROMPT", "token cap per prompt", "runaway p95 41.9 s",
         "**23.5 s**; normal unchanged"],
        ["O6 RAG_FUSED_SQL, RAG_RETRIEVAL_CACHE", "fewer round trips; cache",
         "search at 20 ms RTT 184 ms (5 SQL)", "**110 ms** (2 SQL); hit 51 ms"],
        ["O7 AI_REPAIR_INVALID_JSON", "repair retry for broken JSON",
         "function calling 16/20 AI answers", "**20/20** (p95 1.82 -> 2.89 s)"],
    ], [1.9, 1.6, 1.5, 1.5])
    fig(f2 / "fig_before_after.png", "Figure 7 - Before vs after for each optimisation (one "
        "panel per change, own scale).")
    para("**O2 - overlapping the explain calls.** A SQLAlchemy session must never be used by "
         "two threads, so each explain is split into prepare (database reads, request "
         "thread), generate (the model call, no database, runs in parallel) and finish (log "
         "row, cache, commit, request thread, original order). Errors behave exactly as in "
         "the loop.")
    code("backend/app/ai/parallel.py", "def ordered_map[", 20)
    code("backend/app/services/match_explanation.py", "def explain_many(", 30)
    para("**O3 - one deadline.** Python cannot kill a thread waiting on the network, so a "
         "call under a budget runs on a small pool and we stop *waiting* at the deadline; the "
         "first provider gets half the time when a fallback exists.")
    code("backend/app/ai/chains/base.py", "class Budget:", 32)
    note("Honest reading: O7 makes the p95 slower (1.82 -> 2.89 s) because the 'before' gave "
         "up on 4 of 20 requests; O6's fused SQL gains nothing on the laptop (-4 %) and 40 % "
         "with a database 20 ms away. Throughput and quality are reported next to latency.")


def main() -> int:
    S8 = json.loads((T8 / "reports" / "E8" / "e8_summary.json").read_text())
    S7 = json.loads((T7 / "reports" / "t7_summary.json").read_text())
    none, allm, F, G = S8["mixed"]["none"], S8["mixed"]["all"], S8["final"], S8["gate"]
    u = lambda c, n, k: c["per_users"][str(n)][k]  # noqa: E731
    R7, M7, IMG = S7["reproducibility"], S7["monitoring"], S7["images"]
    cpu = {r["cpus"]: r for r in S7["cpu_limit"]}
    conc = {r["k"]: r for r in S7["concurrency"]}
    lim = {m["memory"]: m for m in S7["memory_limit"]}
    full, slim = IMG["full"], IMG["slim"]
    F8, F7 = T8 / "reports", T7 / "reports" / "figures"

    B.append({"type": "title", "text": "BrandBridge AI - HPC Capstone Consolidated Report: "
              "LLM Inference and Serving (Topic 2), Reproducible Training Pipelines (Topic 7) "
              "and Performance Engineering (Topic 8)"})
    B.append({"type": "subtitle", "text": "Course concepts applied, what was built, where it "
              "is in the code, the parameters of every experiment, the challenges, and the "
              "measured results"})
    B.append({"type": "meta", "text": "IIT Bombay HPC capstone | branch hpc/topic8 | Apple M1, "
              "8 cores, 16 GB (Topics 2, 7, 8); Kaggle 2x Tesla T4 (Topic 2 GPU work) | detailed "
              "logs: hpc/t2/LEARNING_REPORT.md and pdf_report/HPC_Topic2_Report.pdf, "
              "hpc/t7/reports/Topic7_Report.docx, hpc/t8/reports/E8/Topic8_Report_Final.docx"})

    # ================================================================== summary
    h1("Executive summary")
    para("BrandBridge AI is a FastAPI + PostgreSQL/pgvector marketplace that matches creators "
         "with brand campaigns (semantic search, rule-based eligibility, pair scoring, "
         "LLM-written explanations, briefs, agreements and a document assistant). This report "
         "covers three HPC topics on the same code base:")
    bullets([
        "**Topic 2 - High-performance LLM inference and serving.** We deployed open-source "
        "Qwen2.5 models (1.5B, 3B fp16, 7B AWQ int4) on our own vLLM server on a Tesla T4 and "
        "measured batching, KV-cache memory and quantisation under 1-32 concurrent users. "
        "Continuous batching raised the 3B model from 19.3 to 102.2 output tokens/s (5.3x; USL "
        "peak at about 30 users); KV-cache memory was not the limit (no preemptions at 60 % GPU "
        "memory); int4 quantisation bought memory, not speed, on this GPU. In the application "
        "seven measured optimisations around the model cut the LangGraph match start from "
        "9.34 to 1.90 s (4.9x), the first call after a restart from 3.5-4.3 to 1.85 s, and a "
        "runaway reply's p95 from 41.9 to 23.5 s.",
        f"**Topic 7 - Reproducible and automated AI training.** The project's training job "
        f"(the matching weights) runs in a pinned container with version control, experiment "
        f"tracking, resource limits and monitoring. {R7['runs_ok']} runs gave one weights file "
        f"and one NDCG@5 ({R7['ndcg5']['ndcg5_brand_learned']}); two clean builds give a "
        f"byte-identical image; a slim image is {full['size_mb']:.0f} -> "
        f"{slim['size_mb']:.0f} MB; four 1-CPU jobs at once give "
        f"{conc[4]['speedup']:.1f}x the throughput, while one job with 4 CPUs gives "
        f"{cpu[4]['speedup']:.2f}x.",
        f"**Topic 8 - Performance engineering of the API.** We profiled the API under a fixed "
        f"mixed load (1-64 users), classified four bottlenecks and fixed each with the matching "
        f"course technique (caching, one shared model copy, batching, replicas, removing a "
        f"synchronisation cycle). On the same code and one worker: peak throughput "
        f"{none['peak_rps']:.1f} -> {allm['peak_rps']:.1f} req/s ({F['peak_rps_ratio']:.2f}x), "
        f"goodput {none['peak_goodput']:.1f} -> {allm['peak_goodput']:.1f} req/s "
        f"({F['peak_goodput_ratio']:.1f}x), p95 at 64 users "
        f"{ms(u(none, 64, 'p95_mean_ms'))} -> {ms(u(allm, 64, 'p95_mean_ms'))}, server errors "
        f"{u(none, 64, 'err_mean_pct'):.1f} % -> {u(allm, 64, 'err_mean_pct'):.0f} %, cost per "
        f"million requests on Azure B1 ${F['cost_per_million_usd']['none']:.2f} -> "
        f"${F['cost_per_million_usd']['all']:.2f}.",
    ])

    # ================================================================== concepts
    h1("1. Course concepts covered")
    para("Every experiment follows the course loop: **model the expected result first -> "
         "measure -> classify the bottleneck (compute, memory, I/O, synchronisation) -> change "
         "one thing -> re-measure, and keep the change only if it beats the run-to-run "
         "spread.** Every change in all three topics is a setting that is off by default, so "
         "each before/after pair runs the same code. The table maps each concept from the "
         "lectures to the topic (T2, T7, T8) and step where we used it and the evidence.")
    tbl(["Course concept", "Topic: where we applied it", "Evidence / result"], [
        ["Model first, then measure", "T2 decode bandwidth bound; T7 CPU-limit sweep; T8 every "
         "experiment E1-E8", "T8 E5 predicted 25.9 SQL statements per request, measured 25.9; "
         "T8 E4b's refuted prediction led to the deadlock finding"],
        ["Timing discipline (warm-up, repeats, spread, no best-of-N)", "T8 60 s warm-up, 3 "
         "repeats; T7 3 repeats, CV; T2 warm-up requests, 20-96 requests per level, runs "
         "repeated on an idle machine", "T7 run-to-run CV below 3 %; T8 changes kept only "
         "where they beat the spread; T2 O5 runs discarded and repeated after overlapping a "
         "test suite"],
        ["Profiling: sampling, instrumentation, counters, memory", "T2 own step timer, "
         "pyinstrument, py-spy, memray, cProfile, torch.profiler, vLLM /metrics, nvidia-smi; "
         "T8 stack sampler, flame graphs, yappi, pg_stat_statements", "T2: decode 69-91 % of "
         "every LLM path, our code < 0.1 %; T8: corpus rebuild 49 % of CPU, N+1 = 68 of 92 SQL"],
        ["Bottleneck classification", "every hotspot labelled compute / memory / I/O / sync",
         "T2 single-stream decode memory-bandwidth-bound, guided JSON on outlines CPU-bound "
         "(GPU 2-9 % busy); T8 E5 moved the API from I/O- to CPU-bound; T7 load phase "
         "I/O-bound, fit compute-bound"],
        ["Memory bandwidth / roofline-style bound", "T2 A1/A2: bytes read per decoded token",
         "6.2 GB of fp16 weights per token in 39 ms = ~160 GB/s, half the T4's 320 GB/s peak: "
         "one stream is bandwidth-bound, so only batching helps"],
        ["Batching", "T2 vLLM continuous batching (A2); T8 E5 N+1 -> 2 queries, E8 one "
         "scoring call", "T2 19.3 -> 102.2 tokens/s; T8 SQL per request 91.9 -> 25.9 and "
         "54 -> 21"],
        ["Quantisation", "T2 A3 Qwen2.5-7B AWQ int4 vs 3B and 1.5B fp16", "int4 saves memory "
         "but is slower per token on the T4 (48 vs 39 ms): dequantisation costs compute"],
        ["Efficient memory management (KV cache, paging)", "T2 A5 --gpu-memory-utilization "
         "0.60 / 0.75 / 0.90 (vLLM PagedAttention blocks)", "2,726 -> 10,679 KV blocks; zero "
         "preemptions at every setting: for our prompts the KV cache is not the limit"],
        ["Serving metrics: TTFT, TPOT, p50/p95/p99, throughput, goodput", "T2 every sweep; T8 "
         "every load run", "T2: queueing shows in TTFT (0.46 -> 6.9 s), batching in TPOT; T8 "
         f"goodput {F['peak_goodput_ratio']:.1f}x vs throughput {F['peak_rps_ratio']:.2f}x"],
        ["Queueing and concurrency", "T2 P6 capped mock (4 slots), vLLM 1-32 users; T8 1-64 "
         "users", "beyond capacity throughput is flat and every extra user only waits (TTFT "
         "0.3 -> 10.7 s on the capped mock)"],
        ["Amdahl's law", "T8 bound on whole-application gain; T2 LLM share of a request",
         "T8 search 49 % of CPU -> bound 1.95x, measured 1.52x; T2 model time is 98 % of a "
         "call, so app-side work can only remove waits, not model time"],
        ["Strong and weak scaling, Karp-Flatt", "T8 uvicorn workers 1/2/4; T7 CPU limit "
         "1/2/4 and K = 1/2/4 concurrent jobs", "T8 1.75x at 2 workers, serial fraction "
         f"0.14-0.28; T7 one job serial fraction {cpu[4]['karp_flatt']:.2f}, concurrent jobs "
         f"{conc[4]['karp_flatt']:.2f}"],
        ["Universal Scalability Law (USL)", "T2 vLLM throughput vs concurrent requests; T8 "
         "throughput vs users", "T2 sigma 0.15, kappa 0.001, N* ~30, R^2 0.998; T8 kappa "
         f"{none['usl']['kappa']:.4f} -> {allm['usl']['kappa']:.4f}, N* "
         f"{none['usl']['n_star']:.0f} -> {allm['usl']['n_star']:.0f}"],
        ["Overlapping independent waits (parallelism)", "T2 O2 five explain calls in "
         "parallel, DB work kept on the request thread", "LangGraph start 9.34 -> 1.90 s; "
         "overlap factor (LLM time / wall) 1.00 -> 4.95"],
        ["Caching and data locality", "T2 O1 client cache + warm-up, O6 retrieval cache; T8 "
         "E1 corpus cache, E2 query LRU", "T2 cold first call 3.5-4.3 -> 1.85 s, cached search "
         "184 -> 51 ms; T8 search p95 9.54 s -> 170 ms"],
        ["Round trips (latency, not work)", "T2 O6 fused SQL with a database 20 ms away; T8 "
         "30 ms injected round trip", "T2 5 -> 2 statements: search 184 -> 110 ms at 20 ms, "
         "no gain on the laptop"],
        ["Tail latency control (deadlines, caps)", "T2 O3 one budget per chain run, O5 "
         "max_tokens per prompt", "T2 outage p95 9.38 -> 4.43 s; runaway p95 41.9 -> 23.5 s"],
        ["Shared memory / one model copy", "T8 E2 one encoder per process", "peak memory "
         "1834 -> 1488 MB: one worker fits Azure B1"],
        ["Replicas / load balancing", "T8 several uvicorn workers; T2 second T4 idle (two "
         "servers would double capacity)", "T8 2 workers 1.75x; memory rules it out on B1"],
        ["Synchronisation and deadlock", "T8 E4b/E4c threads vs DB connection pool",
         "hold-and-wait cycle found and removed; 5xx at 64 users removed"],
        ["Cost per request", "T2 $ per 1,000 answers on a T4 ($0.526/h); T8 $ per million "
         "requests on Azure B1", "T2 1.5B $0.041, 3B $0.058, 7B-AWQ $0.134 per 1,000 answers; "
         f"T8 ${F['cost_per_million_usd']['none']:.2f} -> "
         f"${F['cost_per_million_usd']['all']:.2f} per million"],
        ["Containers and images", "T7 Dockerfile.train: digest-pinned base, multi-stage, "
         "non-root, lock file, slim image; T2 vLLM in its own pinned Python 3.12 environment",
         f"{full['size_mb']:.0f} -> {slim['size_mb']:.0f} MB; byte-identical rebuilds"],
        ["Resource scheduling (CPU and memory limits)", "T7 docker --cpus / --memory; "
         "packing K jobs", f"{conc[4]['speedup']:.1f}x with K=4; 160 MB limit -> OOM kill "
         "(exit 137)"],
        ["Monitoring and its overhead", "T7 1-second container sampler; T2 nvidia-smi every "
         "1 s and vLLM /metrics every 5 s; T8 timing middleware", f"T7 sampler overhead "
         f"{M7['overhead_pct']:.1f} %; T2 GPU 51-88 % busy at 32 users, GPU 1 idle"],
        ["Reproducibility / version control / experiment tracking", "T7 pins recorded per "
         "run in experiment_runs; T8 parameter ledger per run; T2 pinned vLLM + transformers, "
         "every sweep a row in hpc/results.csv", f"T7 {R7['runs_ok']} runs -> 1 weights SHA; "
         "79 T8 runs with every setting captured"],
    ], [1.6, 2.6, 2.3])
    para("**Course concepts not applied, and why:**")
    bullets([
        "**Prefix caching (T2 A4):** run, but vLLM's prefix-prefill kernel does not compile for "
        "the T4 (compute capability 7.5); it needs an Ampere-class GPU. The static share of each "
        "prompt (48-83 %) was measured instead.",
        "**Tensor parallelism (T2 TP2) and the ONNX int8 encoder (T8 E3):** prepared or "
        "planned, not run for time. No numbers are claimed.",
        "**MPI:** the API serves independent requests and the training job is serial and "
        "small; there is no distributed computation to split.",
        "**Kubernetes:** the project rule is a modular monolith without microservices; "
        "replicas were measured with uvicorn workers and concurrent containers instead.",
    ])

    # ================================================================== test bed
    h1("2. Hardware, software and test bed")
    tbl(["Item", "Topic 2 (LLM serving)", "Topic 7 (training)", "Topic 8 (API)"], [
        ["Machine", "Kaggle: 2x Tesla T4 (16 GB, 320 GB/s, compute 7.5; one used); laptop "
         "Apple M1 for the app-side work", "Apple M1, 8 cores, 16 GB; Docker Desktop with "
         "8 CPUs", "Apple M1, 8 cores, 16 GB, macOS"],
        ["Software", "vLLM 0.9.2 (V0 engine), transformers 4.53.3, torch 2.7.0, llguidance "
         "0.7.30, Python 3.12 env; app: LangChain, LangGraph, OpenAI SDK",
         "python:3.12.16-slim-bookworm and pgvector:pg16, both by digest",
         "Python 3.12, FastAPI, SQLAlchemy 2 (pool 5 + 10), uvicorn, PostgreSQL 16 + "
         "pgvector"],
        ["Models / data", "Qwen2.5-1.5B and 3B Instruct fp16, Qwen2.5-7B Instruct AWQ int4; "
         "synthetic prompts built by the app's own prompt builders (no real user data)",
         "pg_dump of the local snapshot (104 MB, SHA-256 recorded); pinned split file",
         "local snapshot (525 MB; 1,382 creators, 216 campaigns), cloned per run"],
        ["Isolation", "app-side runs use a mock LLM with realistic timing (300 ms TTFT, "
         "25 ms per token); nothing leaves the machine", "throwaway container credentials; "
         "weights recorded, never activated", "mock LLM (1.85 s); 30 ms per SQL statement as "
         "the network"],
        ["Load", "bench.py (async httpx): 1, 4, 8, 16, 32 concurrent requests, 48 per level "
         "(96 for A5)", "the training job itself", "Locust, 12 route groups, 1-64 users, "
         "180 s per step"],
    ], [0.9, 2.2, 1.7, 1.7])
    note("Absolute numbers will differ in production (Groq/Gemini for the LLM, Azure B1 with "
         "1 vCPU for the API); the report compares relative change on fixed hardware.")

    topic2()

    # ================================================================== T7
    h1("4. Topic 7 - Reproducible and automated AI training pipeline")
    para("Objective: a containerised ML training workflow with version control, experiment "
         "tracking, resource scheduling and performance monitoring. The job is the project's "
         "own, scripts/train_matching_weights.py, wrapped by hpc/t7 without changing it.")
    tbl(["Requirement", "How it is met", "Code"], [
        ["Containerised", "digest-pinned base, multi-stage, non-root, packages only from a "
         "lock; DB is a digest-pinned pgvector container restored from a dump",
         "hpc/t7/Dockerfile.train; pipeline.py env"],
        ["Version control", "git SHA, SHA-256 of dump, split file and lock, image ID and base "
         "digests recorded per run; reproducible builds", "pipeline.py pins(); env()"],
        ["Experiment tracking", "one row per run in the project's experiment_runs table and "
         "results.csv", "pipeline.py track()"],
        ["Resource scheduling", "docker --cpus / --memory per run; K jobs side by side; "
         "OOM kill detected", "pipeline.py train_once(), concurrent()"],
        ["Performance monitoring", "docker stats every second: CPU %, memory; overhead "
         "measured", "pipeline.py Monitor"],
        ["Automation / CI", "make targets for every step; CI drift guards and an identical-"
         "rebuild check", "hpc/t7/Makefile; check_drift.py; .github/workflows/ci.yml"],
    ], [1.3, 3.3, 1.9])

    h2("4.1 Containerisation and version control")
    code("hpc/t7/Dockerfile.train", "ARG PYTHON_IMAGE=", 29)
    para("Two clean builds first gave different image IDs though every file was identical. A "
         "file diff, then a layer diff, then a config diff found BuildKit's provenance record "
         "(build time and a random reference). With attestations off, SOURCE_DATE_EPOCH fixed, "
         "timestamps rewritten and no bytecode written, two no-cache builds give the same ID:")
    code("hpc/t7/pipeline.py", "sh(\"docker\", \"buildx\", \"build\"", 4)
    para(f"**Result:** {R7['runs_ok']} runs (CPU limits 1/2/4, memory limits, K jobs, two "
         f"images) and the host venv produced one weights SHA "
         f"({R7['distinct_weights_sha256'][0][:12]}...) and NDCG@5 brand / creator / mutual "
         f"{R7['ndcg5']['ndcg5_brand_learned']} / {R7['ndcg5']['ndcg5_creator_learned']} / "
         f"{R7['ndcg5']['ndcg5_mutual_learned']} (hand-set weights: "
         f"{R7['ndcg5']['ndcg5_brand_hand']}). A slim lock with the 15 packages training "
         f"imports cut the image from {full['size_mb']:.0f} to {slim['size_mb']:.0f} MB and "
         f"the cold build from {full['cold_build_s_mean']:.0f} to "
         f"{slim['cold_build_s_mean']:.0f} s, with the same weights.")
    fig(F7 / "R4_images.png", "Figure 9 - Training image size and build time, full vs slim "
        "lock.")

    h2("4.2 Resource scheduling")
    para(f"**Model:** the monitor showed one job at ~80 % of one core, so more CPUs should not "
         f"help. **Measured:** {cpu[1]['wall_mean_s']:.1f} s at 1 CPU, "
         f"{cpu[4]['wall_mean_s']:.1f} s at 4 ({cpu[4]['speedup']:.2f}x, Karp-Flatt "
         f"{cpu[4]['karp_flatt']:.2f}): the job is serial. Running K jobs with 1 CPU each: "
         f"{conc[1]['jobs_per_hour_mean']:.0f} -> {conc[4]['jobs_per_hour_mean']:.0f} jobs/hour "
         f"at K=4 ({conc[4]['speedup']:.1f}x, {conc[4]['efficiency'] * 100:.0f} % efficiency; "
         f"the loss is the shared database). Memory: 256 MB finishes, 160 MB is killed "
         f"(exit {lim['160m']['exit_code']}). Scheduling rule: 1 CPU and ~300 MB per job, "
         f"and pack jobs rather than cores.")
    code("hpc/t7/pipeline.py", "cmd = [\"docker\", \"run\", \"--name\", name", 4)
    fig(F7 / "R1_cpu_limit.png", "Figure 10 - One training job vs its CPU limit.")
    fig(F7 / "R2_concurrency.png", "Figure 11 - Jobs per hour vs concurrent jobs (1 CPU "
        "each).", 5.2)

    h2("4.3 Monitoring and experiment tracking")
    para(f"The job has two phases: ~13 s loading data at ~60 % CPU (I/O-bound) and ~8 s "
         f"fitting at 100 % of one core (compute-bound). The 1 s sampler costs "
         f"{M7['overhead_pct']:.1f} % ({M7['on_mean_s']:.1f} vs {M7['off_mean_s']:.1f} s). "
         f"Each successful run becomes one experiment_runs row with every pin and metric.")
    code("hpc/t7/pipeline.py", "class Monitor(threading.Thread)", 23)
    code("hpc/t7/pipeline.py", "def track(row: dict)", 15)
    fig(F7 / "R3_monitor.png", "Figure 12 - CPU and memory over one run, against the memory "
        "limits tried.")

    h2("4.4 Automation and CI")
    code("hpc/t7/check_drift.py", "def crlf_files()", 10)
    code(".github/workflows/ci.yml", "name: Build twice without cache", 13)
    para("A planted second Alembic head and a planted CRLF file both made the drift guard "
         "fail, as intended (checked locally). Both CI checks run from the next push.")

    # ================================================================== T8
    h1("5. Topic 8 - Performance engineering of the API")
    h2("5.1 Baseline and bottlenecks (E0)")
    para("The baseline peaked at 5.7 req/s (matching v2 on) at about 25-32 users; beyond that "
         "throughput fell (USL contention term) and at 64 users requests failed with database "
         "pool time-outs. Three profilers agreed on four bottlenecks:")
    tbl(["Bottleneck", "Class", "Evidence", "Fixed by"], [
        ["Search rebuilt a ~46k-row corpus and re-encoded on every request", "I/O + compute",
         "49 % of CPU; 10 SQL per search", "E1, E2"],
        ["Opportunities loaded requirements and brand per campaign (N+1)", "I/O",
         "~92 SQL per request, 68 from the N+1", "E5"],
        ["40 threads share 15 DB connections", "Synchronisation", "pool time-outs at "
         "64 users", "E4, E4c"],
        ["Exclusions suggestions re-scored the campaign once per rule", "Compute + I/O",
         "score_campaign the top CPU user after E5", "E8"],
    ], [2.6, 1.1, 1.8, 0.8])
    fig(F8 / "E0_baseline/figures/F2_throughput_usl.png", "Figure 1 - Baseline throughput "
        "vs users with the USL fit (E0).")
    fig(F8 / "E0_baseline/figures/F4_flame.png", "Figure 2 - Flame graph at 8 users (E0): "
        "wide frames are where CPU time goes.", 6.0)
    para("**How it is measured.** The test bed adds a timing middleware and SQL hooks only "
         "when PERF_INSTRUMENTATION is on; the hook also injects the 30 ms round trip:")
    code("backend/app/core/perf.py", "def install_sql_hooks", 13)

    h2("5.2 E1 + E2 - Search corpus cache and one shared encoder (caching, shared memory)")
    para("**Model:** search is 49 % of CPU, so Amdahl bounds the whole-application gain at "
         "1.95x. **Change:** E1 keeps the search corpus (vector matrix and keyword tokens) in "
         "process memory with a version counter and TTL, so scoring is one matrix-vector "
         "product; E2 keeps one encoder per process for search, refresh and RAG, with an LRU of "
         "query vectors. **Gate:** 800/800 identical search results. **Result:** search p95 at "
         "16 users 9.54 s -> 170 ms (56x), SQL per search 10 -> 2, peak memory 1834 -> "
         "1488 MB; whole application 5.7 -> 8.6 req/s (1.52x, inside the 1.95x bound).")
    code("backend/app/services/search_cache.py", "def corpus_cache()", 11)
    code("backend/app/ai/embeddings/search_encoder.py", "def shared_encoder(", 14)
    fig(F8 / "E1E2/figures/G1_search_ramp.png", "Figure 3 - Search-only ramp: p95 and "
        "throughput, E0 vs E1 + E2.")

    h2("5.3 E5 - Batching the Opportunities queries (batching)")
    para("**Model:** 91.9 statements x 30 ms = 2.76 s of round trips; batching 68 of them "
         "into 2 predicts 25.9 statements (3.55x). **Gate:** 200/200 identical responses. "
         "**Result:** exactly 25.9 statements; Opportunities p95 at 8 users 3.34 s -> 741 ms "
         "(4.5x); whole application 1.20x (Amdahl bound 1.36x). After E5 the API process ran "
         "at 84 % of one core: **the bottleneck moved from I/O to CPU.**")
    code("backend/app/services/discovery.py", "if settings.perf_opportunities_batch:", 6)
    code("backend/app/repositories/campaign_repo.py", "def requirements_for(", 6)
    fig(F8 / "E5/figures/H1_opportunities_ramp.png", "Figure 4 - Opportunities-only ramp "
        "before and after batching.")

    h2("5.4 E4 - Worker processes: strong and weak scaling (replicas)")
    para("Because one process was CPU-bound, E4 ran the same code on 1, 2 and 4 uvicorn "
         "workers. Strong scaling: 2 workers 1.75x (87 % efficiency), 4 workers 2.18x (55 %); "
         "Karp-Flatt serial fraction 0.14 and 0.28; Amdahl fit f = 0.26; weak-scaling "
         "efficiency 94-103 %. Each worker loads its own encoder and caches (2.6 GB at 2, "
         "3.4 GB at 4), above B1's 1.75 GB, so B1 stays at 1 worker.")
    fig(F8 / "E4/figures/K2_scaling.png", "Figure 5 - Strong scaling: speed-up, efficiency "
        "and Karp-Flatt metric vs workers.")

    h2("5.5 E4b / E4c - A deadlock, explained and removed (synchronisation)")
    para("**Model:** capping threads at the pool size (15 = 15) should move waiting from the "
         "pool to the thread queue. **Refuted:** the process deadlocked at 64 users (54 % "
         "errors, 4 % CPU). The sign-in dependency held a DB connection while the endpoint "
         "waited for a second thread: a hold-and-wait cycle. **E4c** returns the sign-in "
         "connection once the user is loaded. With the default 40 threads, throughput at 64 "
         "users 8.6 -> 11.7 req/s, p95 19.5 -> 8.9 s, errors removed.")
    code("backend/app/api/deps.py", "# Topic 8 E4c", 4)
    code("backend/app/services/auth_service.py", "def _end_read_transaction", 15)
    code("backend/app/main.py", "if settings.perf_threadpool_limit is not None", 4)
    fig(F8 / "E4/figures/K5_release.png", "Figure 6 - E4c: throughput, p95 and errors with "
        "and without releasing the sign-in connection.")

    h2("5.6 E8 - One scoring call for the exclusions suggestions (batching)")
    r0, r1 = S8["ramp"]["x0"], S8["ramp"]["x1"]
    para(f"The suggestions made one score_campaign call per relaxable rule, reloading the same "
         f"data each time. The rule groups are disjoint and each pair scores on its own, so one "
         f"call with every rule relaxed gives the same lists. **Gate:** {G['identical']}/"
         f"{G['campaigns']} campaigns identical; calls {G['calls_before']} -> "
         f"{G['calls_after']}; SQL {G['statements_before']:.0f} -> "
         f"{G['statements_after']:.0f}. **Result:** p95 at 1 user "
         f"{ms(u(r0, 1, 'p95_mean_ms'))} -> {ms(u(r1, 1, 'p95_mean_ms'))}, but peak throughput "
         f"{r0['peak_rps']:.2f} vs {r1['peak_rps']:.2f} req/s. **Classification explains it:** "
         f"the removed work was mostly I/O wait, while capacity is set by CPU on one core.")
    code("backend/app/services/discovery.py", "def _shadow_rankings(", 20)
    code("backend/app/services/pair_scoring.py", "def relax(run", 16)
    fig(F8 / "E8/figures/L1_exclusions_ramp.png", "Figure 7 - Exclusions ramp (cache off): "
        "E8 improves latency at low load, not saturated throughput.")

    h2("5.7 Final result: every change off vs on, on the same code")
    para("Same commit and mixed load, matching v2 on, 1 worker (what B1 runs), 3 repeats: no "
         "Topic 8 setting on vs E1 + E2 + E5 + E4c + E8. Every change is a setting that is off "
         "by default (backend/app/core/config.py), so both columns run the same code.")
    rows = [[str(n), f"{u(none, n, 'rps_mean'):.1f} -> {u(allm, n, 'rps_mean'):.1f}",
             f"{ms(u(none, n, 'p95_mean_ms'))} -> {ms(u(allm, n, 'p95_mean_ms'))}",
             f"{ms(u(none, n, 'p99_mean_ms'))} -> {ms(u(allm, n, 'p99_mean_ms'))}",
             f"{none['goodput'][str(n)]['goodput_rps']:.1f} -> "
             f"{allm['goodput'][str(n)]['goodput_rps']:.1f}",
             f"{u(none, n, 'err_mean_pct'):.1f} -> {u(allm, n, 'err_mean_pct'):.1f}"]
            for n in STEPS]
    tbl(["Users", "req/s", "p95", "p99", "goodput req/s", "5xx %"], rows,
        [0.6, 1.1, 1.4, 1.4, 1.2, 0.9])
    fig(F8 / "E8/figures/L3_mixed.png", "Figure 8 - Mixed load: no change, everything before "
        "E8, everything with E8 (mean of 3, min-max bars, USL fits).")
    code("backend/app/core/config.py", "# Topic 8 E1 (app/services/search_cache.py)", 26)

    # ================================================================== parameters
    h1("6. Parameters at each stage of the experiments")
    h2("6.1 Topic 2 - LLM serving")
    tbl(["Stage", "Parameters", "Measured"], [
        ["P5/P6 mock LLM", "300 ms TTFT, 25 ms per token, fixed seed; capped at 4 at once "
         "for the queueing run; MOCK_LLM_ERROR_EVERY=5 for exact failure counts; 'runaway' "
         "mode for O5", "p50/p95, TTFT, TPOT, req/s"],
        ["bench.py (all GPU sweeps)", "async httpx, OpenAI API, streamed; concurrency "
         "1, 4, 8, 16, 32; 48 requests per level, 2 warm-up; --stop-error-rate 0.5",
         "e2e, TTFT, TPOT, tokens/s, answers/s"],
        ["A1 Hugging Face baseline", "Qwen2.5-3B fp16, batch 1, transformers, torch.profiler "
         "trace", "39.8 ms per token, 15.4 tok/s"],
        ["A2 continuous batching", "vLLM 0.9.2, Qwen2.5-3B, --dtype half, --max-model-len "
         "4096, --gpu-memory-utilization 0.90, prefix caching off; RAG prompts (20) and chain "
         "prompts (10, guided JSON, --guided-decoding-backend guidance)", "throughput, "
         "latency, USL"],
        ["A3 model size and quantisation", "Qwen2.5-1.5B fp16; Qwen2.5-7B-Instruct-AWQ "
         "(int4); concurrency 1, 8, 32", "tok/s, p50, GPU busy, $ / 1,000"],
        ["A4 prefix caching", "--enable-prefix-caching (crashed on the T4: switched off)",
         "-"],
        ["A5 KV-cache memory", "--gpu-memory-utilization 0.60 / 0.75 / 0.90 at 32 users, 96 "
         "requests", "KV blocks, preemptions, tok/s"],
        ["A7 structured output", "30 prompts guided (json_schema) vs 30 schema-in-prompt, one "
         "at a time", "valid on first try, latency"],
        ["Monitoring (all GPU runs)", "nvidia-smi every 1 s; vLLM /metrics every 5 s; server "
         "logs", "GPU busy, memory, KV usage"],
        ["P9 O1-O7 (scenarios.py)", "mock LLM; 5-20 runs per scenario; --set name=value per "
         "flag; O3 chain timeout 2 s, retries 2, budget 5 s; O6 30 questions x 3, RTT 0 / 1 / "
         "20 ms via a delay proxy; O5 caps RAG 224, explain 160, brief 512 tokens",
         "p50/p95, calls, answers, SQL count"],
    ], [1.5, 3.6, 1.4])
    h2("6.2 Topic 7 - parameters of each stage")
    tbl(["Stage", "Parameters", "Runs", "Measured"], [
        ["env", "DB container 2 CPUs / 2 GB, restored from bb_t7.dump; slim image built with "
         "SOURCE_DATE_EPOCH=1764547200, provenance/SBOM off", "-", "image ID, digests"],
        ["sweep (CPU)", "--cpus 1, 2, 4; --memory 2g; 3 repeats each; monitor on", "9",
         "wall time, CPU %, peak memory, weights SHA"],
        ["smoke", "first containerised run, full image, --cpus 2, --memory 2g", "1",
         "same weights as the host venv"],
        ["memory limit", "--cpus 2; --memory 256m and 160m (swap = memory)", "2",
         "exit code, OOM flag"],
        ["slim image check", "slim image, --cpus 1, --memory 1g, 3 repeats", "3",
         "same weights SHA as the full image"],
        ["concurrent", "K = 1, 2, 4 jobs at once; 1 CPU, 1 GB each; 3 repeats", "21",
         "jobs per hour, makespan, same weights"],
        ["monitor overhead", "--cpus 1, monitor off, 3 repeats", "3", "wall time vs "
         "monitor on"],
        ["builds", "full (109 pins) vs slim (15 pins) lock; 2 cold builds each (no cache) + "
         "1 warm", "6", "size, build time, start time, identical IDs"],
        ["fixed in the image", "PYTHONHASHSEED=0; OMP/OPENBLAS/MKL_NUM_THREADS=1; user "
         "uid 10001", "-", "-"],
    ], [1.1, 3.2, 0.5, 1.7])

    h2("6.3 Topic 8 - fixed for every run")
    tbl(["Parameter", "Value"], [
        ["Hardware", "Apple M1, 8 cores, 16 GB; PostgreSQL 16.15 (Homebrew, x86_64 under "
         "Rosetta - a recorded confound)"],
        ["DB pool", "pool_size 5, max_overflow 10, pool_timeout 30 s; Postgres "
         "max_connections 100"],
        ["Injected DB round trip", "30 ms before every SQL statement"],
        ["Encoder", "multilingual-e5-small, pinned revision fd1525a9, torch on Apple MPS, "
         "7 threads"],
        ["Load", "steps 1, 2, 4, 8, 16, 32, 64 users; 180 s per step (90 s for single-route "
         "ramps); 60 s warm-up; think time 1-3 s; seed 20261129"],
        ["Mock LLM", "fixed 1.85 s, valid JSON"],
        ["Repeats", "3 for every mixed comparison; mean with min-max"],
        ["Recording", "every run's settings captured and hashed (parameters_sha256) in "
         "hpc/t8/parameters_ledger.csv and diffed against the previous stage"],
    ], [1.6, 4.9])
    h2("6.4 Topic 8 - what changed at each stage")
    para("From the parameter ledger (smoke checks left out). Shapes: mixed = all 12 route "
         "groups; ramp = one route group; soak = fixed load for profiling.")
    tbl(["Exp.", "Stage (shape)", "Runs", "Workers", "Threads", "Matching v2",
         "Changes on", "Step", "Other"], ledger(),
        [0.45, 1.5, 0.45, 0.6, 0.6, 0.65, 1.3, 0.5, 1.2])
    # ================================================================== challenges
    h1("7. Challenges and how we solved them")
    tbl(["Topic", "Challenge", "Impact", "Resolution"], [
        ["T2", "Kaggle's Python 3.13 vs vLLM 0.9.2 (the last version known to run on a T4)",
         "vLLM would not install", "vLLM in its own Python 3.12 environment (uv); server "
         "is a separate process"],
        ["T2", "Unpinned transformers clashed with vLLM ('aimv2' registered twice)", "every "
         "server crashed on import", "pinned transformers 4.53.x; install cell imports the "
         "server module and stops early"],
        ["T2", "Notebook name clash (import bench replaced the bench function)", "a whole "
         "GPU run lost", "renamed; a laptop test runs all cells in order with the mock as "
         "vLLM"],
        ["T2", "Guided JSON fell back to outlines (CPU grammar)", "~90 s per request, GPU "
         "2-9 % busy", "llguidance backend: 240/240 answered, sweep 86 % faster"],
        ["T2", "Prefix caching kernel does not compile on the T4", "A4 not measurable",
         "recorded; static prompt share measured instead; needs an Ampere GPU"],
        ["T2", "Guided replies that never finish (1,200 tokens)", "'valid' JSON that is "
         "useless", "O5 token caps; count finish_reason = length as a failure"],
        ["T2", "Random failure rate gave zero failures with a fixed seed", "baseline "
         "showed no timeouts", "deterministic 'every 5th request fails' mode in the mock"],
        ["T2", "Benchmark overlapped the unit-test suite", "explain p99 1.9 -> 6.5 s",
         "rows discarded, re-run on an idle machine"],
        ["T8", "Real LLM and social APIs are slow, paid and variable", "noisy, costly load tests",
         "local mock LLM at a fixed 1.85 s; platforms off; results compare relative change"],
        ["T8", "Local DB has no network latency", "would hide the N+1 problem", "30 ms sleep "
         "before each statement (perf.py), test bed only"],
        ["T8", "Mac sleep and background jobs during long runs", "gaps in the timeline",
         "a run counts only if it covers the planned time without a gap; invalid runs "
         "re-run"],
        ["T8", "Postgres runs as x86_64 under Rosetta", "slower DB than native", "recorded as a "
         "confound in every run; same for all variants"],
        ["T8", "E4b prediction refuted: deadlock at 64 users", "54 % errors", "traced to a "
         "hold-and-wait between threads and DB connections; fixed by E4c"],
        ["T8", "E8 improved latency but not capacity", "risk of over-claiming", "classified the "
         "removed work as I/O wait; reported the latency gain only"],
        ["T8", "Multi-worker memory (2.6-3.4 GB) exceeds Azure B1", "E4 gain not deployable on B1",
         "kept 1 worker; E2 shared encoder keeps one worker inside 1.75 GB"],
        ["T2/T8", "Merge with the team branch (releaseHPC)", "conflicting chain settings; a default "
         "budget of 0 would break LLM routing", "merged both sides, kept the 12 s budget, "
         "fixed test stubs; backend suite green except one known test"],
        ["T7", "Docker image IDs differed between identical builds", "no reproducible image",
         "file, layer and config diffs found the provenance record; disabled it, fixed "
         "SOURCE_DATE_EPOCH, no bytecode"],
        ["T7", "Training split file not in git; host DB only on localhost", "container could not "
         "train", "split file copied from the frozen container and checked against its "
         "pinned SHA; DB moved into its own container"],
        ["T7", "Full image 1.2 GB with unused packages", "slow builds", "import tracing -> slim "
         "lock of 15 packages, same weights"],
        ["T7", "Monitoring perturbs the measurement", "biased timings", "measured overhead "
         "(5.2 %) with monitor on vs off"],
    ], [0.5, 1.9, 1.5, 2.6])

    # ================================================================== conclusion
    h1("8. Conclusion and next steps")
    bullets([
        "**Topic 2:** one decode stream is memory-bandwidth-bound, so continuous batching is "
        "the lever (5.3x tokens/s on the 3B, USL peak ~30 users); KV-cache memory was not the "
        "limit for our prompts; int4 quantisation saved memory but not time on the T4; and "
        "around the model, overlapping independent calls, deadlines, token caps and fewer "
        "round trips cut the app's waits (LangGraph start 4.9x faster).",
        "**Topic 8:** profiling first found four bottlenecks of different classes; each was "
        "fixed with the matching course technique and a correctness gate, and every change is a setting, so "
        "before/after runs use the same code.",
        f"On one worker the API now serves {F['peak_rps_ratio']:.2f}x the throughput and "
        f"{F['peak_goodput_ratio']:.1f}x the goodput, with no errors at 64 users and about a "
        "quarter of the cost per request.",
        "Amdahl's law bounded every whole-application gain; measured gains fell at or below "
        "the bound, and the gaps are explained by the next bottleneck taking over.",
        "**Topic 7:** the training pipeline is reproducible end to end (same weights, metric "
        "and image ID) "
        "and the scheduling rule follows from Karp-Flatt: pack 1-CPU jobs, do not give one "
        "job more cores.",
        "**Limitations:** GPU results come from one Kaggle T4 and synthetic prompts; the app-side "
        "work and Topic 8 used a mock LLM; one machine with the load generator on the same "
        "cores; "
        "fixed DB delay; encoder on the Apple GPU while B1 is CPU-only; CI checks run from "
        "the next push.",
        "**Next:** prefix caching and tensor parallelism on an Ampere GPU, a second vLLM "
        "replica on the idle T4, store exclusions suggestions at generate time, vectorise "
        "pair scoring, E3 ONNX int8 encoder.",
    ])
    note("Reproduce: hpc/t2/LEARNING_REPORT.md (notebook hpc/t2/notebooks/vllm_t4.ipynb), "
         "hpc/t7/README.md and hpc/t8/README.md. Detailed logs: "
         "hpc/t2/pdf_report/HPC_Topic2_Report.pdf, "
         "hpc/t8/reports/E8/Topic8_Report_Final.docx (every Topic 8 table and parameter diff), "
         "hpc/t7/reports/Topic7_Report.docx.")

    OUT.mkdir(parents=True, exist_ok=True)
    content = {"title": B[0]["text"],
               "footer": "BrandBridge AI · HPC consolidated report (Topics 2, 7, 8)", "blocks": B}
    (OUT / "report_content.json").write_text(json.dumps(content, indent=1, ensure_ascii=False))
    print(OUT / "report_content.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
