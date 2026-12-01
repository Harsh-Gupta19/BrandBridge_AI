"""The concise Topic 8 technical report (about 10 pages), in the course's section order:
objective, baseline, hardware and setup, approaches, performance analysis, results, conclusion.
The full experiment log is reports/E8/Topic8_Report_Final.docx (the appendix).

    hpc/t8/.venv/bin/python hpc/t8/scripts/build_concise_report.py
    node hpc/t8/docx/render_docx.js reports/Final/report_content.json \
        reports/Final/Topic8_Technical_Report.docx      (from hpc/t8, Node 22)

The final before/after numbers are read from reports/E8/e8_summary.json; the per-experiment
numbers are the ones in each experiment's summary (reports/E1E2, E5, E4, E8).
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
R = HERE / "reports"
OUT = R / "Final"
STEPS = [1, 2, 4, 8, 16, 32, 64]


def ms(v: float) -> str:
    return f"{v / 1000:.2f} s" if v >= 1000 else f"{v:.0f} ms"


def main() -> int:
    S = json.loads((R / "E8" / "e8_summary.json").read_text())
    none, allm, F = S["mixed"]["none"], S["mixed"]["all"], S["final"]
    G = S["gate"]
    u = lambda c, n, k: c["per_users"][str(n)][k]  # noqa: E731
    B: list[dict] = []

    def h1(t): B.append({"type": "h1", "text": t})
    def h2(t): B.append({"type": "h2", "text": t})
    def para(t): B.append({"type": "p", "text": t})
    def note(t): B.append({"type": "note", "text": t})
    def bullets(items): B.append({"type": "bullets", "items": items})
    def tbl(head, rows, widths): B.append({"type": "table", "head": head, "rows": rows,
                                           "widths": widths})
    def fig(path, caption, width=6.3):
        f = R / path
        if f.exists():
            B.append({"type": "image", "path": str(f), "caption": caption, "width_in": width})

    B.append({"type": "title", "text": "HPC Topic 8 - Performance Engineering of an Enterprise "
              "AI Application: BrandBridge AI"})
    B.append({"type": "subtitle", "text": "Technical report: baseline, profiling, five "
              "optimisation techniques and their measured effect"})
    B.append({"type": "meta", "text": "IIT Bombay HPC capstone | branch hpc/topic8 | Apple M1, "
              "8 cores, 16 GB | full experiment log: reports/E8/Topic8_Report_Final.docx"})

    # ------------------------------------------------------------------ summary
    h1("Summary")
    para(f"BrandBridge AI is a FastAPI + PostgreSQL/pgvector marketplace that matches creators "
         f"with brand campaigns, with semantic search, rule-based eligibility, pair scoring and "
         f"LLM-assisted text. We measured its API under a fixed mixed load of 1 to 64 users, "
         f"profiled it, and changed one thing at a time. Each change is a setting that is off by "
         f"default, so every before/after pair runs the same code. On the same code, 1 worker "
         f"and 3 repeats, all kept changes together raise peak throughput from "
         f"{none['peak_rps']:.1f} to {allm['peak_rps']:.1f} req/s "
         f"({F['peak_rps_ratio']:.2f}x) and peak goodput (requests answered within their "
         f"route's target) from {none['peak_goodput']:.1f} to {allm['peak_goodput']:.1f} req/s "
         f"({F['peak_goodput_ratio']:.1f}x). At 64 users p95 falls from "
         f"{ms(u(none, 64, 'p95_mean_ms'))} to {ms(u(allm, 64, 'p95_mean_ms'))} and server "
         f"errors from {u(none, 64, 'err_mean_pct'):.1f} % to {u(allm, 64, 'err_mean_pct'):.0f} "
         f"%. The estimated cost per million requests on Azure B1 falls from "
         f"${F['cost_per_million_usd']['none']:.2f} to ${F['cost_per_million_usd']['all']:.2f}.")

    # ------------------------------------------------------------------ 1
    h1("1. Objective")
    para("Serve more users, faster, on the same small server: the production target is Azure "
         "App Service B1 (1 vCPU, 1.75 GB). The project is graded on depth of analysis, so the "
         "method matters as much as the numbers. Every experiment follows the course loop:")
    bullets([
        "**Model first:** state the expected bound before measuring.",
        "**Measure:** warm-up excluded, 3 repeats, mean with min-max spread; p50/p95/p99, "
        "throughput and goodput.",
        "**Classify the bottleneck:** compute, memory, I/O or synchronisation, from profiles.",
        "**Change one thing,** behind a setting, with a correctness gate (same output).",
        "**Re-measure;** keep the change only if it beats the run-to-run spread.",
    ])

    # ------------------------------------------------------------------ 2
    h1("2. Hardware, software and test bed")
    tbl(["Item", "Value"], [
        ["Machine", "Apple M1, 8 cores, 16 GB, macOS (all runs on the same machine)"],
        ["Software", "Python 3.12, FastAPI (sync handlers, AnyIO threadpool of 40), "
         "SQLAlchemy 2 (pool 5 + 10), PostgreSQL 16 + pgvector, uvicorn 1 worker"],
        ["Data", "local snapshot of the shared database (525 MB; 1,382 creators, 216 "
         "campaigns), cloned fresh for every run; content hash in data_manifest.json"],
        ["Network", "30 ms sleep before each SQL statement (stand-in for the database "
         "round trip)"],
        ["External services", "LLM replaced by a local mock (1.85 s, valid JSON); social "
         "platforms blanked; nothing leaves the machine"],
        ["Load", "Locust, mixed workload over 12 route groups, think time 1-3 s; 60 s "
         "warm-up, then 180 s at 1, 2, 4, 8, 16, 32, 64 users"],
        ["Validity", "a run counts only if it covers the planned time with no gap (e.g. a "
         "Mac sleep); every run's parameters are captured and diffed"],
        ["Profilers", "yappi (CPU and wall), a stack sampler and flame graphs, "
         "pg_stat_statements + auto_explain, cProfile, per-request SQL counts"],
    ], [1.6, 4.9])
    note("Absolute numbers on Azure B1 will be lower (1 vCPU, no 30 ms sleep but a real "
         "network); the report compares relative change on one machine.")

    # ------------------------------------------------------------------ 3
    h1("3. Baseline and bottleneck classification")
    para("The baseline (E0, 25 valid runs) peaked at 5.7 req/s with the matching v2 screens on "
         "and 7.4 req/s with them off, at about 25-32 users; past that point throughput fell "
         "(the USL contention term dominates), and at 64 users requests failed with database "
         "pool time-outs. The final comparison in section 6 re-runs this baseline on the "
         "current code (6.5 req/s), which removes the effect of code merged since E0.")
    fig("E0_baseline/figures/F2_throughput_usl.png", "Figure 1 - Baseline throughput vs users "
        "with the Universal Scalability Law fit (E0).")
    para("Three profilers agreed on where the time went:")
    tbl(["Bottleneck (E0 profile)", "Class", "Evidence", "Fixed by"], [
        ["Search rebuilt a ~46k-row corpus and re-encoded on every request", "I/O + compute",
         "49 % of CPU; 10 SQL per search", "E1, E2"],
        ["Opportunities loaded each campaign's requirements and brand separately (N+1)",
         "I/O (round trips)", "~92 SQL per request, 68 of them the N+1", "E5"],
        ["40 threads share 15 DB connections", "Synchronisation", "pool time-outs (5xx) "
         "at 64 users", "E4, E4c"],
        ["Exclusions suggestions re-scored the campaign once per rule", "Compute + I/O",
         "score_campaign the top CPU user after E5", "E8"],
    ], [2.6, 1.1, 1.8, 0.8])
    fig("E0_baseline/figures/F4_flame.png", "Figure 2 - Flame graph of the API at 8 users "
        "(E0): wide frames are where CPU time goes.", width=6.0)

    # ------------------------------------------------------------------ 4
    h1("4. Approaches: five optimisation techniques")
    tbl(["Technique (course)", "Experiment and setting", "What changed"], [
        ["Caching / data locality", "E1 PERF_SEARCH_CORPUS_CACHE", "the search corpus (vector "
         "matrix and keyword tokens) stays in process memory with a version counter and TTL; "
         "scoring becomes one matrix-vector product"],
        ["Shared memory / one model copy", "E2 PERF_SHARED_ENCODER", "one encoder per process "
         "for search, refresh and RAG, plus an LRU of query vectors"],
        ["Batching (raises arithmetic intensity)", "E5 PERF_OPPORTUNITIES_BATCH; "
         "E8 PERF_EXCL_ONCE", "68 per-campaign queries become 2 = ANY queries; the exclusions "
         "suggestions score every rule's creators in one call instead of one call per rule"],
        ["Parallelism: replicas", "E4 uvicorn --workers 1/2/4", "more processes behind one "
         "port (strong and weak scaling)"],
        ["Removing a synchronisation cycle", "E4c PERF_RELEASE_AUTH_CONNECTION", "the sign-in "
         "check returns its DB connection before the endpoint waits for a thread"],
    ], [1.7, 1.9, 2.9])
    para("Each change has a correctness gate before any timing: 800/800 identical search "
         "results (E1/E2), 200/200 identical Opportunities responses (E5), "
         f"{G['identical']}/{G['campaigns']} identical exclusions suggestions (E8), and unit "
         "tests in the backend suite.")

    # ------------------------------------------------------------------ 5
    h1("5. Performance analysis, experiment by experiment")
    h2("5.1 E1 + E2: search corpus cache and one shared encoder")
    para("Search p95 at 16 users fell from 9.54 s to 170 ms (56x; the plan's target was 5x), "
         "peak search throughput rose from 2.4 to 29.8 req/s, and SQL per search from 10 to 2. "
         "Peak memory fell from 1834 to 1488 MB with E2 alone. **Amdahl:** search was 49 % of "
         "CPU, so the whole application could gain at most 1.95x; it gained 1.52x (peak "
         "5.7 -> 8.6 req/s), because other routes then dominated.")
    fig("E1E2/figures/G1_search_ramp.png", "Figure 3 - Search-only ramp: p95 and throughput, "
        "E0 vs E1 + E2.")
    h2("5.2 E5: batching the Opportunities queries")
    para("Model first: 91.9 statements x 30 ms = 2.76 s of round trips; batching 68 of them "
         "into 2 predicts 25.9 statements (0.78 s, 3.55x). Measured: exactly 25.9 statements; "
         "Opportunities p95 at 8 users 3.34 s -> 741 ms (4.5x) and users within the 1 s target "
         "0 -> 32. The whole application gained 1.20x (Amdahl predicted 1.36x): after E5 the "
         "single API process ran at 84 % of one core, so **the bottleneck moved from I/O to "
         "CPU** (the Python GIL).")
    fig("E5/figures/H1_opportunities_ramp.png", "Figure 4 - Opportunities-only ramp: p95 and "
        "throughput before and after batching.")
    h2("5.3 E4: worker processes, strong and weak scaling")
    para("Because one process was CPU-bound, E4 ran the same code on 1, 2 and 4 worker "
         "processes. Strong scaling: 2 workers 1.75x (efficiency 87 %), 4 workers 2.18x (55 %); "
         "Karp-Flatt serial fraction 0.14 and 0.28; Amdahl fit f = 0.26; weak-scaling "
         "efficiency 94-103 %. The multi-worker peaks sit at the largest load tested, so the "
         "speed-ups are lower bounds. Each worker loads its own encoder and caches (2.6 GB and "
         "3.4 GB in total), which exceeds B1's 1.75 GB, so B1 stays at 1 worker.")
    fig("E4/figures/K2_scaling.png", "Figure 5 - Strong scaling: speed-up, efficiency and "
        "Karp-Flatt metric vs workers.")
    h2("5.4 E4b and E4c: a deadlock, explained and removed")
    para("The model predicted that capping threads at the pool size (15 = 15) would move "
         "waiting from the pool to the thread queue. Instead the process deadlocked at 64 users "
         "(54 % errors, 4 % CPU): the sign-in dependency held a connection while the endpoint "
         "waited for a second thread, a hold-and-wait cycle. E4c releases that connection after "
         "the user is loaded. With the default 40 threads it raised throughput at 64 users from "
         "8.6 to 11.7 req/s, cut p95 from 19.5 to 8.9 s and removed the remaining errors.")
    fig("E4/figures/K5_release.png", "Figure 6 - E4c: throughput, p95 and errors with and "
        "without releasing the sign-in connection.")
    h2("5.5 E8: one scoring call for the exclusions suggestions")
    r0, r1 = S["ramp"]["x0"], S["ramp"]["x1"]
    para(f"The suggestions made one score_campaign call per relaxable rule, reloading the same "
         f"data each time. One call for all rules gives identical output "
         f"({G['identical']}/{G['campaigns']} campaigns), {G['calls_before']} -> "
         f"{G['calls_after']} calls and {G['statements_before']:.0f} -> "
         f"{G['statements_after']:.0f} SQL statements. With the suggestion cache off, p95 at "
         f"1 user fell from {ms(u(r0, 1, 'p95_mean_ms'))} to {ms(u(r1, 1, 'p95_mean_ms'))}, "
         f"beyond the spread up to 8 users, but peak throughput stayed "
         f"{r0['peak_rps']:.2f} vs {r1['peak_rps']:.2f} req/s. **Classification explains "
         f"it:** the removed work was mostly waiting on the database, while capacity is set by "
         f"CPU work on one core. Latency improved; capacity did not.")
    fig("E8/figures/L1_exclusions_ramp.png", "Figure 7 - Exclusions ramp with the cache off: "
        "E8 improves latency at low load, not the saturated throughput.")

    # ------------------------------------------------------------------ 6
    h1("6. Results: every change off vs on, on the same code")
    para("The same commit and mixed load, matching v2 on, 1 worker (what B1 runs), 3 repeats "
         "each: no Topic 8 setting on, against E1 + E2 + E5 + E4c + E8.")
    rows = []
    for n in STEPS:
        rows.append([str(n), f"{u(none, n, 'rps_mean'):.1f} -> {u(allm, n, 'rps_mean'):.1f}",
                     f"{ms(u(none, n, 'p95_mean_ms'))} -> {ms(u(allm, n, 'p95_mean_ms'))}",
                     f"{ms(u(none, n, 'p99_mean_ms'))} -> {ms(u(allm, n, 'p99_mean_ms'))}",
                     f"{none['goodput'][str(n)]['goodput_rps']:.1f} -> "
                     f"{allm['goodput'][str(n)]['goodput_rps']:.1f}",
                     f"{u(none, n, 'err_mean_pct'):.1f} -> {u(allm, n, 'err_mean_pct'):.1f}"])
    tbl(["Users", "req/s", "p95", "p99", "goodput req/s", "5xx %"], rows,
        [0.6, 1.1, 1.4, 1.4, 1.2, 0.9])
    fig("E8/figures/L3_mixed.png", "Figure 8 - Mixed load: no change, everything before E8, "
        "everything with E8 (mean of 3, bars min-max; lines are USL fits).")
    wins = [n for n in STEPS if F["per_users"][str(n)]["beats_spread_rps"]]
    un, ua = none["usl"], allm["usl"]
    bullets([
        f"**Throughput** {none['peak_rps']:.1f} -> {allm['peak_rps']:.1f} req/s "
        f"({F['peak_rps_ratio']:.2f}x); beyond the run-to-run spread at "
        f"{', '.join(map(str, wins))} users.",
        f"**Goodput** {none['peak_goodput']:.1f} -> {allm['peak_goodput']:.1f} req/s "
        f"({F['peak_goodput_ratio']:.1f}x): more requests now meet their latency target.",
        f"**Scalability (USL)** contention kappa {un['kappa']:.4f} -> {ua['kappa']:.4f}; the "
        f"best user count N* {un['n_star']:.0f} -> {ua['n_star']:.0f}.",
        f"**Errors** at 64 users {u(none, 64, 'err_mean_pct'):.1f} % -> "
        f"{u(allm, 64, 'err_mean_pct'):.0f} %.",
        f"**Cost per million requests on B1** (about $13.14 a month, at the goodput peak): "
        f"${F['cost_per_million_usd']['none']:.2f} -> ${F['cost_per_million_usd']['all']:.2f}. "
        "This assumes a B1 core matches one M1 core, which is optimistic; the ratio is the "
        "useful number.",
        "**Memory:** E2 cut peak RSS from 1834 to 1488 MB, which keeps one worker inside B1.",
        "**At 1 user** throughput is within the spread and p95 is slightly higher "
        f"({ms(u(none, 1, 'p95_mean_ms'))} -> {ms(u(allm, 1, 'p95_mean_ms'))}) on about 65 "
        "requests per run; the gains grow with load, where queueing dominates.",
    ])
    fig("E8/figures/L4_groups.png", "Figure 9 - p95 per route group at 8 and 32 users, no "
        "change vs every change; the bar marks each group's target.")

    # ------------------------------------------------------------------ 7
    h1("7. Conclusion")
    bullets([
        "Profiling first found four bottlenecks of different classes (I/O round trips, "
        "repeated compute, a synchronisation cycle, CPU on one core); each was fixed with the "
        "technique that matches its class, and each fix kept the output identical.",
        "Together the kept changes deliver 1.78x throughput and 4.1x goodput on one worker, "
        "remove errors at 64 users and lower the cost per request about fourfold, without new "
        "hardware.",
        "Amdahl's law predicted every whole-application gain from the share of time the "
        "change touched; the measured gains fell at or below the bound, and the gaps are "
        "explained by the next bottleneck taking over (CPU after E5).",
        "A refuted prediction (E4b) led to the most useful finding: a hold-and-wait deadlock "
        "between threads and connections, removed in E4c.",
        "**Limitations:** one machine (Apple M1) with the load generator on the same cores; "
        "a mock LLM at a fixed 1.85 s; a fixed 30 ms database delay; the encoder ran on the "
        "Apple GPU, while B1 is CPU-only.",
        "**Next:** store the exclusions suggestions when matching runs (cold p95 below "
        "300 ms), vectorise pair scoring (the remaining CPU cost), and the ONNX int8 encoder "
        "(E3) for memory on B1.",
    ])
    note("Reproduce: hpc/t8/README.md. Full experiment log with every table, figure and "
         "parameter diff: reports/E8/Topic8_Report_Final.docx; every setting per experiment: "
         "reports/1-Topic8 Parameters Reference.pdf.")

    OUT.mkdir(parents=True, exist_ok=True)
    content = {"title": B[0]["text"], "blocks": B}
    (OUT / "report_content.json").write_text(json.dumps(content, indent=1, ensure_ascii=False))
    print(OUT / "report_content.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
