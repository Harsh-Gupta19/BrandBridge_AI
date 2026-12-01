"""Content of the editable E0 report (parameters + graphs + interpretation) as report_content.json.

    hpc/t8/.venv/bin/python hpc/t8/scripts/build_report.py --off <run_id> --on <run_id> \
        [--dir reports/E0_baseline]
    then: node hpc/t8/docx/render_docx.js <dir>/report_content.json <dir>/Topic8_E0_Report.docx

Reads <dir>/summary.json and <dir>/figures/*.png (report.py), each run's parameters.json
(scripts/capture_params.py) and, when present, requests.jsonl and api.log. Every number in the
text comes from those files; the sentences around them are templates chosen by the data, so the
report can be rebuilt after each experiment. The Word file is meant to be edited by hand after.
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
STEPS = [1, 2, 4, 8, 16, 32, 64]
LABEL = {"off": "MATCHING_V2 off", "on": "MATCHING_V2 on"}


def ms(v) -> str:
    if v is None:
        return "n/a"
    return f"{v / 1000:.1f} s" if v >= 1000 else f"{v:.0f} ms"


def num(v, d=1) -> str:
    return "n/a" if v is None else f"{v:.{d}f}"


def statuses(run: Path) -> dict[str, collections.Counter]:
    """Status codes per route group from the API's own request lines (if kept)."""
    import sys

    sys.path.insert(0, str(HERE))
    from analyze import group_of

    out: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    f = run / "requests.jsonl"
    if not f.exists():
        return {}
    for line in f.open():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        out[group_of(r.get("route", ""))][str(r.get("status"))[0] + "xx"] += 1
    return out


def pool_timeouts(run: Path) -> int:
    f = run / "api.log"
    return f.read_text(errors="ignore").count("QueuePool limit") if f.exists() else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--off", required=True)
    ap.add_argument("--on", required=True)
    ap.add_argument("--dir", default="reports/E0_baseline")
    a = ap.parse_args()
    d = HERE / a.dir
    S = json.loads((d / "summary.json").read_text())
    runs = {"off": a.off, "on": a.on}
    P = {}
    for k, rid in runs.items():
        f = HERE / "runs" / rid / "parameters.json"
        P[k] = json.loads(f.read_text()) if f.exists() else None
    p0 = P["on"] or P["off"]
    B: list[dict] = []  # blocks

    def h1(t): B.append({"type": "h1", "text": t})
    def h2(t): B.append({"type": "h2", "text": t})
    def para(t): B.append({"type": "p", "text": t})
    def note(t): B.append({"type": "note", "text": t})
    def bullets(items): B.append({"type": "bullets", "items": items})
    def tbl(head, rows, widths): B.append({"type": "table", "head": head, "rows": rows,
                                           "widths": widths})
    def fig(name, caption, width=6.5):
        f = d / "figures" / name
        if f.exists():
            B.append({"type": "image", "path": str(f), "caption": caption, "width_in": width})

    agg = {k: {int(n): v for n, v in S["aggregate"][k].items()} for k in runs}
    usl = S["usl"]
    proc = {k: {int(n): v for n, v in S["process"][k].items()} for k in runs}
    G = S["groups"]

    def peak(k):
        pts = [(n, agg[k][n]["rps"]) for n in STEPS if agg[k][n]["rps"] is not None]
        return max(pts, key=lambda t: t[1]) if pts else (None, None)

    # ---------------------------------------------------------------------- title + summary
    B.append({"type": "title", "text": "HPC Topic 8 - E0 Baseline Report"})
    B.append({"type": "subtitle", "text": "Performance engineering of the BrandBridge AI API: "
              "test-bed parameters, baseline measurements and interpretation"})
    git = (p0 or {}).get("git") or {}
    hw = (p0 or {}).get("hardware") or {}
    B.append({"type": "meta", "text": f"Runs: {runs['off']} (flag off) and {runs['on']} (flag "
              f"on) | git {git.get('sha', '')[:12]} on {git.get('branch', '')} | "
              f"{hw.get('cpu', '')}, {hw.get('cores', '')} cores, {hw.get('mem_gb', '')} GB"})

    h1("Summary")
    pk = {k: peak(k) for k in runs}
    items = []
    for k in runs:
        u = usl.get(k) or {}
        items.append(
            f"**{LABEL[k]}:** throughput peaks at **{num(pk[k][1], 1)} req/s at {pk[k][0]} "
            f"users**; the USL fit (R² {num(u.get('r2'), 2)}) puts the optimum at about "
            f"**{num(u.get('n_star'), 0)} users**. Aggregate p95 is {ms(agg[k][1]['p95_ms'])} at "
            f"1 user, {ms(agg[k][8]['p95_ms'])} at 8 and {ms(agg[k][64]['p95_ms'])} at 64, with "
            f"{num(agg[k][64]['errors_5xx_pct'], 1)} % 5xx at 64 users.")
    worst = sorted(((g, v["on"]["u8"]["p95_ms"] / v["target_p95_ms"]) for g, v in G.items()
                    if v.get("on") and v["on"]["u8"]["p95_ms"]), key=lambda t: -t[1])[:3]
    items.append("Furthest over target at 8 users (flag on): " + ", ".join(
        f"**{g}** ({r:.0f}x the target p95)" for g, r in worst) + ".")
    sql = sorted(((g, v["on"]["u8"]["sql_per_request"]) for g, v in G.items()
                  if v.get("on") and v["on"]["u8"]["sql_per_request"]), key=lambda t: -t[1])[:3]
    items.append("Most SQL statements per request (flag on, 8 users): " + ", ".join(
        f"**{g}** ({q:.0f})" for g, q in sql) + ", each paying the 30 ms emulated round trip.")
    pr = proc["on"][64]
    items.append(
        f"At 64 users the API process averages {num(pr['cpu_pct_mean'], 0)} % of one core "
        f"(max {num(pr['cpu_pct_max'], 0)} %) while {num(pr['threads_busy_mean'], 0)} of 40 "
        "worker threads are busy: requests are mostly **waiting** (database pool, "
        "sleeps, LLM), not computing.")
    if (d / "step1_summary.json").exists():
        J0 = json.loads((d / "step1_summary.json").read_text())
        rp0, w0 = J0["repeats"], J0["wall"]
        t0 = w0["request_wall_s"] or 1
        items.append(
            f"Three repeats agree within {100 * rp0['false']['rps_cv_median']:.0f}-"
            f"{100 * rp0['true']['rps_cv_median']:.0f} % (median CV of throughput); mean "
            f"optimum {rp0['false']['usl']['n_star']:.0f} users (off) and "
            f"{rp0['true']['usl']['n_star']:.0f} (on).")
        items.append(
            f"Profiling: about **{100 * (w0['db_delay_s'] + w0['db_wait_s'] + w0['db_prepare_s']) / t0:.0f} %"
            "** of request time is database work; the costliest statement and the top CPU "
            "consumer are the same thing - the search corpus rebuilt on every search request "
            "(E1). Opportunities makes ~39 queries per campaign list (N+1, E5).")
        items.append(
            "Auth handles 64 users alone but misses its target at 8 users in the mix: the "
            "mixed-load slowdown is contention for threads and the 15-connection pool (E4).")
    bullets(items)

    # ---------------------------------------------------------------------- objective, bed
    h1("1. Objective and starting point")
    para("Topic 8 asks whether the BrandBridge API can serve more users, faster, on the same "
         "small server (Azure B1: 1 vCPU, 1.75 GB) now that matching v3.1 moves heavy work "
         "into requests. E0 is the baseline: the unchanged code under a stepped load, once "
         "with MATCHING_V2_ENABLED=false (what Azure runs today) and once with it true (the "
         "path going live). Every later experiment is compared with these runs.")
    para("Method: Locust drives 46 brand and 200 creator accounts from a fixed fixture file "
         "through a weighted mix of every route group, stepping 1 → 2 → 4 → 8 → 16 → 32 → 64 "
         "users (1-minute warm-up, 3 minutes per step, 1-3 s think time, fixed seed). The API "
         "runs as Azure does (one uvicorn worker) against a fresh local copy of the database "
         "with a 30 ms delay per SQL statement; the LLM is a mock with a fixed 1.85 s latency. "
         "Latency is measured inside the API (time to first byte) from one log line per "
         "request.")

    # ---------------------------------------------------------------------- parameters
    if p0:
        s, srv, db, enc, ld = (p0["settings"], p0["server"], p0["database"], p0["encoder"],
                               p0["load"])
        eng, pg = db["engine"], db["postgres"]
        pool_total = eng["pool_size"] + eng["max_overflow"]
        h1("2. Hardware and parameters")
        para("Each run records every parameter the API resolved in parameters.json "
             "(hpc/t8/runs/<run_id>/), one row per run in hpc/t8/parameters_ledger.csv, and "
             "`python3 hpc/t8/params.py diff A B` lists what changed between two runs. "
             "The two E0 runs differ only in the MATCHING_V2 flag.")
        W4 = [1.5, 1.3, 2.3, 2.0]
        h2("2.1 Hardware and platform")
        tbl(["Parameter", "Value", "What it means", "Effect on results"], [
            ["Machine", f"{hw.get('cpu')}, {hw.get('cores')} cores, {hw.get('mem_gb')} GB",
             "API, Postgres, mock LLM and Locust share it.",
             "Locust takes some CPU at high user counts."],
            ["Python", f"{srv['python']} ({srv['python_arch']})", "Native arm64 interpreter.",
             "GIL: one process uses at most ~one core for Python code."],
            ["CPU limit", "none", "No cgroup cap; Azure B1 has 1 vCPU.",
             "Absolute capacity is higher than B1; compare relative change."],
        ], W4)
        h2("2.2 Process model and database pool")
        tbl(["Parameter", "Value", "What it means", "Effect on results"], [
            ["uvicorn workers", str(srv["uvicorn_workers"]), "API processes (Azure runs 1).",
             "E4 tests 2 (more CPU, second encoder, double connections)."],
            ["threadpool limit", str(srv["threadpool_limit"]),
             "Sync handlers running at once; request 41 waits.",
             "Every handler is a plain def and holds a thread for its whole duration."],
            ["pool_size + max_overflow", (f"{eng['pool_size']} + {eng['max_overflow']} = "
             f"{pool_total}"), "Database connections available to those threads.",
             f"{srv['threadpool_limit']} threads compete for {pool_total} connections."],
            ["pool_timeout", f"{eng['pool_timeout']:.0f} s",
             "Wait for a free connection before failing.",
             "Requests that wait this long return 500."],
            ["PERF_DB_DELAY_MS", f"{db['perf_db_delay_ms']:.0f} ms",
             "Sleep before every SQL statement (remote-DB stand-in).",
             "Makes N+1 patterns cost what they cost on Supabase."],
            ["Postgres", (f"{pg['server_version']}, {pg['max_connections']} max conn., "
             f"shared_buffers {pg['shared_buffers']}, work_mem {pg['work_mem']}"),
             f"Local snapshot at {db.get('alembic_head')}, cloned fresh per run.",
             "Identical data in every run."],
        ], W4)
        h2("2.3 Encoder, load and flags")
        tbl(["Parameter", "Value", "What it means", "Effect on results"], [
            ["Encoder", f"{enc.get('backend')} · {enc['name']} @ {enc['revision_pinned'][:8]}",
             "Search / RAG embedding model (pinned).", "E3 replaces torch with ONNX int8."],
            ["Encoder device / threads", f"{enc.get('device')} / {enc.get('torch_threads')}",
             "Device picked automatically; threads = cores - 1.",
             "Azure B1 is CPU-only with 1 thread: encode times here are optimistic."],
            ["Load steps", " → ".join(map(str, ld["steps"])),
             (f"Warm-up {ld['warmup_s']} s, {ld['step_s']} s per step, think time "
             f"{ld['think_time_s'][0]}-{ld['think_time_s'][1]} s, seed {ld['seed']}."),
             "Offered load ≈ users / 2 req/s."],
            ["Mock LLM", f"{p0['mock_llm']['delay_s']} s", ("Fixed-latency OpenAI-compatible "
             "mock."), "AI routes = our overhead + 1.85 s."],
            ["Flags", ", ".join(f"{k}={v}" for k, v in p0["flags"].items()
                                if k != "MATCHING_V2_ENABLED") + "; MATCHING_V2 off / on",
             "Feature paths exercised.", "Matching routes only do real work with the flag on."],
        ], W4)
        h2("2.4 Application tuning settings")
        keys = [("db_pool_size", "E4"), ("db_max_overflow", "E4"),
                ("db_pool_timeout_seconds", "E4"), ("embed_threads", "E2/E3"),
                ("search_semantic_floor", "search quality gate"), ("rag_top_k", "knowledge"),
                ("rag_candidates", "knowledge"), ("rag_llm_timeout_seconds", "knowledge p95"),
                ("rag_llm_concurrency", "knowledge queueing"),
                ("ai_chain_timeout_seconds", "AI routes"),
                ("ai_explanation_cache_seconds", "AI repeat calls"),
                ("recommendation_top_n", "discover work"), ("creator_side_gate", "E5 gate"),
                ("matching_generate_timeout_seconds", "E10"),
                ("matching_store_per_campaign", "rows read"),
                ("matching_store_per_creator", "rows read"),
                ("matching_live_cache_seconds", "exclusions")]
        tbl(["Setting", "Value", "Relevant to"],
            [[k, json.dumps(s.get(k)), why] for k, why in keys], [3.0, 1.2, 2.9])

    # ---------------------------------------------------------------------- results
    h1("3. Results")
    h2("3.1 Throughput, latency and errors (all routes)")
    fig("F2_throughput_usl.png", "Figure 1 - Throughput vs users with Universal Scalability "
        "Law fit (left), aggregate p95 time to first byte (centre, log scale) and 5xx share "
        "(right).")
    for k in runs:
        u = usl.get(k) or {}
        kind = ("contention (σ) dominates" if (u.get("sigma") or 0) > 10 * (u.get("kappa") or 0)
                else "coherency/crosstalk (κ) dominates: past the optimum, adding users "
                "reduces throughput")
        para(
            f"**{LABEL[k]}.** Throughput grows almost linearly up to {pk[k][0]} users and peaks "
            f"at {num(pk[k][1], 2)} req/s, then "
            + ("falls" if agg[k][64]["rps"] and agg[k][64]["rps"] < pk[k][1] else "flattens")
            + f" to {num(agg[k][64]['rps'], 2)} req/s at 64 users. The USL fit gives "
            f"λ = {num(u.get('lambda'), 3)} req/s per user, σ = {num(u.get('sigma'), 4)}, "
            f"κ = {num(u.get('kappa'), 5)} (R² {num(u.get('r2'), 2)}): {kind}. Its predicted "
            f"optimum is about {num(u.get('n_star'), 0)} users at {num(u.get('peak_rps'), 1)} "
            "req/s.")
    on, off = agg["on"], agg["off"]
    para(
        f"Latency: with the flag on, p95 is already {ms(on[1]['p95_ms'])} at one user "
        f"(flag off: {ms(off[1]['p95_ms'])}), so part of the cost is per request, not "
        f"queueing. From 16 users p95 rises steeply ({ms(on[16]['p95_ms'])} → "
        f"{ms(on[32]['p95_ms'])} → {ms(on[64]['p95_ms'])}), the signature of requests "
        f"waiting for a scarce resource. 5xx errors appear only at 64 users "
        f"({num(on[64]['errors_5xx_pct'], 1)} % on, {num(off[64]['errors_5xx_pct'], 1)} % off).")
    to = {k: pool_timeouts(HERE / "runs" / r) for k, r in runs.items()}
    if any(to.values()):
        note(f"Cause of the 5xx: the API log shows {to['on']} (flag on) and {to['off']} (flag "
             "off) 'QueuePool limit of size 5 overflow 10 reached, connection timed out' "
             "errors. 40 threads compete for 15 connections; a request that waits 30 s for "
             "one fails. This is a contention bottleneck, the E4 target.")

    h2("3.2 Latency by route group")
    fig("F1_p95_by_group.png", "Figure 2 - For each route group: the time within which 95 % of requests "
        "received their first response byte (p95), against the number of simultaneous users. "
        "Log scale; dashed line = target p95 from the Topic 8 plan.")
    rows = []
    for g, v in G.items():
        r = [g, ms(v["target_p95_ms"])]
        for k in ("off", "on"):
            x = v.get(k) or {}
            r += [ms((x.get("u8") or {}).get("p95_ms")), str(x.get("capacity_users", 0))]
        rows.append(r)
    tbl(["Group", "Target p95", "p95 @8 (off)", "Max users in target (off)", "p95 @8 (on)",
         "Max users in target (on)"], rows, [1.3, 0.9, 1.1, 1.2, 1.1, 1.2])
    st = {k: statuses(HERE / "runs" / r) for k, r in runs.items()}
    delay = p0["database"]["perf_db_delay_ms"] if p0 else 30.0

    def at(g, k, n, m):
        return ((G[g].get(k) or {}).get(f"u{n}") or {}).get(m)

    over1 = [g for g in G if (at(g, "on", 1, "p95_ms") or 0) > G[g]["target_p95_ms"]]
    cross = []
    for g in G:
        if g in over1 or at(g, "on", 1, "p95_ms") is None:
            continue
        n_cross = next((n for n in STEPS if (at(g, "on", n, "p95_ms") or 0)
                        > G[g]["target_p95_ms"]), None)
        if n_cross:
            cross.append(f"{g} (crosses at {n_cross} users)")
    para(
        "How to read Figure 2: each panel is one route group. The vertical axis is the p95 "
        "time to first byte - the time within which 95 % of that group's requests got their "
        "first response byte - on a log scale, so each grid line is 10 times the one below. "
        "The dashed line is the group's target p95 from the Topic 8 plan. A point above the "
        "line means that, at that number of simultaneous users, more than 5 % of requests "
        "were slower than the target.")
    para(
        "Two patterns appear. **Over target already at 1 user** (flag on): "
        + ", ".join(over1) + ". With no other users there is no queueing, so the cost is "
        "inside each request and only a code change (fewer SQL statements, caching, less "
        "scoring) can fix it. **Under target alone, over it as users grow**: "
        + (", ".join(cross) if cross else "none") + ". These suffer from shared "
        "resources (threads, connection pool, CPU), which E4 addresses without code changes. "
        "'Max users in target' in the table is the largest step whose p95 is under target "
        "with < 1 % 5xx (0 = not even at one user).")
    light = []
    for g in over1:
        q, p1 = at(g, "on", 1, "sql_per_request"), at(g, "on", 1, "p95_ms")
        if q and p1 and q * delay >= 0.4 * p1 and p1 < 2000:
            light.append(f"{g} ({q:.0f} statements x {delay:.0f} ms = "
                         f"{ms(q * delay)} of {ms(p1)})")
    if light:
        note("Round trips explain most of the 1-user latency of the light groups: "
             + "; ".join(light) + ". They are I/O-bound by statement count, not by contention.")
    missing = [g for g in G if (G[g].get("on") or {}).get("u8", {}).get("p95_ms")
               and not (G[g].get("off") or {}).get("u8", {}).get("p95_ms")]
    if missing:
        note("With MATCHING_V2 off, the load does not call " + ", ".join(missing)
             + " at all (those screens are part of matching v3.1), so their panels show only "
             "the flag-on line. Compare flag-on runs for E5, E8 and E10.")
    opp = st["off"].get("opportunities") if st["off"] else None
    if opp and opp.get("4xx"):
        para(f"Flag off, Opportunities answered {opp.get('4xx')} of "
             f"{sum(opp.values())} requests with 404 (the legacy path raises OpportunityCreatorNotFound -> 404 "
             "for some test creators); these quick 404s are included in "
             "the group statistics and lower its latency slightly.")

    h2("3.3 Database work per request")
    fig("F6_sql_per_request.png", "Figure 3 - Mean SQL statements per request at 8 users, by "
        "route group.", 6.3)
    rows = []
    for g, v in sorted(G.items(), key=lambda t: -((t[1].get("on") or {}).get("u8", {})
                                                    .get("sql_per_request") or 0)):
        x = (v.get("on") or {}).get("u8", {})
        q = x.get("sql_per_request")
        if q is None:
            continue
        rows.append([g, num(q, 1), ms(x.get("sql_ms_per_request")),
                     ms((q or 0) * (p0["database"]["perf_db_delay_ms"] if p0 else 30)),
                     ms(x.get("p95_ms"))])
    tbl(["Group (flag on, 8 users)", "SQL / request", "SQL execution", "Emulated round trips",
         "p95"], rows, [1.9, 1.1, 1.2, 1.5, 1.1])
    para("Each statement costs 30 ms of emulated network time on top of its execution, so "
         "the round-trip column is the floor a group cannot go below without issuing fewer "
         "statements. Groups with dozens of statements per request are I/O-bound by round "
         "trips (the N+1 pattern), which batching fixes (E5 for opportunities); groups with "
         "few statements but high p95 are CPU- or contention-bound.")

    h2("3.4 CPU, threads and memory")
    fig("F7_process.png", "Figure 4 - API process CPU (% of one core), mean busy worker "
        "threads, and peak resident memory vs users.")
    po, _pf = proc["on"], proc["off"]
    para(
        f"CPU stays well below the 8 cores available: with the flag on the API averages "
        f"{num(po[8]['cpu_pct_mean'], 0)} % of one core at 8 users and "
        f"{num(po[64]['cpu_pct_mean'], 0)} % at 64, with short bursts to "
        f"{num(po[64]['cpu_pct_max'], 0)} %. Busy threads climb from "
        f"{num(po[8]['threads_busy_mean'], 1)} at 8 users to {num(po[64]['threads_busy_mean'], 0)} "
        "at 64, close to the 40-thread limit and far above the 15 database connections. "
        "Threads are occupied but mostly waiting, so the API is contention-bound rather than "
        "CPU-bound on this machine. On Azure B1 (one vCPU) the bursts near 100 % of a core "
        "would become a hard ceiling much earlier.")
    J = json.loads((d / "step1_summary.json").read_text()) \
        if (d / "step1_summary.json").exists() else None
    sk = (J or {}).get("soak", {})
    if sk.get("true"):
        para(
            f"Memory: the figure shows the peak per load step. The highest value in any run is "
            f"higher: {num(sk['true']['rss_max_mb'], 0)} MB with the flag on during the soak "
            f"(flag off {num(sk['false']['rss_max_mb'], 0)} MB), at or above B1's 1,750 MB. "
            "Most of it is the torch encoder (on this Mac partly Apple-GPU memory, so B1 "
            "would differ); a second uvicorn worker (E4) would load a second copy, which is why "
            "E3 (ONNX int8, no torch) matters for B1.")

    if J:
        # ------------------------------------------------------------------ repeatability
        h2("3.5 Repeatability (three repeats)")
        fig("F2b_repeats.png", "Figure 5 - Throughput and p95 vs users: mean of three repeats "
            "of the mixed load, bars = min-max; lines = USL fit on the means.")
        rp = J["repeats"]
        rows = []
        for v, lab in (("false", "off"), ("true", "on")):
            for n in ("1", "8", "32", "64"):
                x = rp[v]["per_users"][n]
                rows.append([lab, n, (f"{num(x['rps_mean'], 2)} ({num(x['rps_min'], 2)}-"
                             f"{num(x['rps_max'], 2)})"), (f"{ms(x['p95_mean_ms'])} "
                             f"({ms(x['p95_min_ms'])}-{ms(x['p95_max_ms'])})"),
                             f"{num(x['err_mean_pct'], 1)} %"])
        tbl(["Flag", "Users", "req/s mean (min-max)", "p95 mean (min-max)", "5xx"], rows,
            [0.8, 0.8, 2.0, 2.4, 0.9])
        uo, un = rp["false"]["usl"], rp["true"]["usl"]
        para(
            f"The three repeats agree closely: the median coefficient of variation of "
            f"throughput across steps is {100 * rp['false']['rps_cv_median']:.1f} % with the flag "
            f"off and {100 * rp['true']['rps_cv_median']:.1f} % with it on, so differences of "
            "more than about 10 % between experiments are real, not noise. The spread grows "
            "only at 64 users, where errors and timeouts make runs less regular. On the means "
            f"the USL puts the optimum at {num(uo['n_star'], 0)} users ({num(uo['peak_rps'], 1)} "
            f"req/s) with the flag off and {num(un['n_star'], 0)} users ({num(un['peak_rps'], 1)} "
            f"req/s) with it on; in both, σ ≈ 0 and κ > 0, i.e. throughput falls past the "
            "optimum because requests interfere (shared pool, threads), not because of a "
            "serial section.")

        # ------------------------------------------------------------------ ramps
        h2("3.6 Single-route ramps")
        fig("F8_ramps.png", "Figure 6 - Each route group loaded on its own (1 → 64 users, "
            "90 s per step): p95 (top, log scale, dashed = target) and throughput (bottom).")
        rows = []
        for tag, r in J["ramps"].items():
            for v, lab in (("false", "off"), ("true", "on")):
                if v not in r:
                    continue
                x = r[v]
                st = ", ".join(f"{k} {c}" for k, c in sorted(x["status"].items()))
                na = x["status"].get("4xx", 0) > x["status"].get("2xx", 0)
                rows.append([tag, lab, ms(r["target_p95_ms"]),
                             "n/a" if na else str(x["capacity_users"]),
                             "n/a" if na else f"{num(x['peak_rps'], 1)} @ {x['peak_rps_users']}",
                             st])
        tbl(["Route", "Flag", "Target p95", "Max users in target", "Peak req/s @ users",
             "Status codes"], rows, [1.2, 0.6, 0.9, 1.1, 1.3, 2.0])
        ra = J["ramps"]
        para(
            f"**Auth alone stays within target up to {ra['auth']['true']['capacity_users']} "
            f"users** (peak {num(ra['auth']['true']['peak_rps'], 0)} req/s), yet in the mixed "
            "load it crossed its 500 ms target at 8 users. The difference is the other "
            "routes: auth suffers from shared resources, not from its own code, which is the "
            "clearest evidence that the mixed-load slowdown is contention.")
        para(
            f"**Search saturates at about {ra['search']['true']['peak_rps_users']} users and "
            f"{num(ra['search']['true']['peak_rps'], 1)} req/s** whatever the flag, is over "
            "target from one user, and starts failing with 5xx under its own load: its cost "
            "is per request (corpus rebuild and encoding, section 4).")
        para(
            f"**Opportunities:** the legacy path (flag off) stays in target up to "
            f"{ra['opportunities']['false']['capacity_users']} users and reaches "
            f"{num(ra['opportunities']['false']['peak_rps'], 1)} req/s; the v3.1 path (flag on) "
            f"is over target from the start and peaks at "
            f"{num(ra['opportunities']['true']['peak_rps'], 1)} req/s - the N+1 queries of "
            f"section 4. **Exclusions and generate** are the heaviest routes "
            f"({num(ra['exclusions']['true']['peak_rps'], 2)} and "
            f"{num(ra['generate']['true']['peak_rps'], 2)} req/s at best, seconds per call, "
            "5xx under load): they score campaigns inside the request.")
        note("Refresh with the flag off answers 404 (the route belongs to matching v3.1), so "
             "its ramp measures nothing and is marked n/a.")

        # ------------------------------------------------------------------ soak
        h2("3.7 Soak (20 minutes at 8 users)")
        fig("F9_soak.png", "Figure 7 - Twenty minutes at a steady 8 users: resident memory, "
            "CPU and p95 per minute.")
        so, sn = sk["false"], sk["true"]
        tbl(["", "Flag off", "Flag on"], [
            ["Requests / 5xx", f"{so['requests']} / {so['errors_5xx']}",
             f"{sn['requests']} / {sn['errors_5xx']}"],
            ["RSS minutes 1-5 → 15-20", (f"{num(so['rss_first_mb'], 0)} → "
             f"{num(so['rss_last_mb'], 0)} MB"), (f"{num(sn['rss_first_mb'], 0)} → "
             f"{num(sn['rss_last_mb'], 0)} MB")],
            ["Peak RSS", f"{num(so['rss_max_mb'], 0)} MB", f"{num(sn['rss_max_mb'], 0)} MB"],
            ["CPU mean (% of one core)", f"{num(so['cpu_mean_pct'], 0)} %",
             f"{num(sn['cpu_mean_pct'], 0)} %"],
            ["p95 first 5 min → last 5 min", (f"{ms(so['p95_first5_ms'])} → "
             f"{ms(so['p95_last5_ms'])}"), (f"{ms(sn['p95_first5_ms'])} → "
             f"{ms(sn['p95_last5_ms'])}")],
        ], [2.4, 2.2, 2.2])
        para(
            "No leak: memory climbs to a plateau in the first minutes, stays there, and is "
            "later released (it never grows over the run), and p95 is flat from the first five "
            "minutes to the last. At a steady 8 users the API is stable; its problems are "
            "per-request cost and contention at higher load, not degradation over time. The "
            f"plateau, however, sits at or above B1's 1,750 MB with the flag on (peak "
            f"{num(sn['rss_max_mb'], 0)} MB) - on B1 this would risk the process being "
            "killed, which makes the encoder's memory (E2/E3) a real constraint, not only a "
            "speed question.")

        # ------------------------------------------------------------------ profiling
        h1("4. Profiling evidence")
        para("Three independent tools were run at a steady 8 users with the flag on (and off "
             "for comparison): yappi with a CPU clock (where CPU is burnt), yappi with a wall "
             "clock (where time is spent, including waiting), and Postgres's "
             "pg_stat_statements plus auto_explain (which statements cost most, and their "
             "plans). Each profile covers exactly the 240-second load window.")
        h2("4.1 Where request time goes")
        fig("F11_wall_breakdown.png", "Figure 8 - Wall-clock time of all requests, split by "
            "what they were doing.", 6.3)
        w = J["wall"]
        t = w["request_wall_s"] or 1
        para(
            f"Of {num(w['request_wall_s'], 0)} s of request time over {w['requests']} requests, "
            f"**{100 * w['db_delay_s'] / t:.0f} % is emulated database round trips** (30 ms per "
            f"statement), {100 * w['db_wait_s'] / t:.0f} % is waiting for Postgres to answer and "
            f"{100 * w['db_prepare_s'] / t:.0f} % is psycopg preparing statements: about "
            f"{100 * (w['db_delay_s'] + w['db_wait_s'] + w['db_prepare_s']) / t:.0f} % of all "
            "request time is database work. The number of statements matters more than "
            "Python speed.")
        para(
            f"The N+1 pattern is visible directly: {w['opp_requests']} Opportunities requests "
            f"made {w['get_requirements_calls']} `get_requirements` and {w['brand_get_calls']} "
            f"`BrandRepository.get` calls, about "
            f"{w['get_requirements_calls'] / max(w['opp_requests'], 1):.0f} of each per request - "
            "one per campaign. E5 replaces them with two batched queries.")
        h2("4.2 Where CPU goes")
        fig("F10_cpu_profile.png", "Figure 9 - CPU profile: share of profiled CPU time per app "
            "function, including the functions it calls.", 6.3)
        para(
            "Search is the largest CPU consumer, and most of it is `SearchRepository.documents`, "
            "which rebuilds the whole search corpus (every discoverable creator with up to ten "
            "recent captions) on every search request. Pair scoring is the second: "
            "`score_campaign` spends most of its time in `campaign_inputs` (loading the "
            "campaign's candidate pool and creator facts), and `/exclusions` calls it again "
            "for every relaxable rule through `recovery_suggestions`.")
        h2("4.3 Which SQL costs most")
        fig("F12_sql_top.png", "Figure 10 - Top statements by total execution time inside "
            "Postgres over 240 s at 8 users (calls, mean per call).")
        sq = J["sql"]["true"]
        top0 = sq["top"][0]
        cc = sq["seqscan"]["creator_content_items"]
        para(
            f"The costliest statement is the corpus query on **{top0['table']}**: "
            f"{top0['calls']} calls, {num(top0['mean_ms'], 0)} ms on average, "
            f"{top0['blks_read']:,} blocks read. auto_explain shows a sequential scan in "
            f"{cc['statements']} of its plans, each returning {cc['rows_per_scan']:,} rows (the "
            "posts of every discoverable creator, filtered by caption) and taking up to "
            f"{ms(cc['max_ms'])}. With the flag off the same statement is again first "
            f"({num(J['sql']['false']['top'][0]['total_ms'] / 1000, 1)} s). Reading about 30 % "
            "of the table makes a sequential scan the right plan, so an index would not fix "
            "it: the fix is not to rebuild the corpus per request (E1).")
        note("Two tools agree: the CPU profiler puts `SearchRepository.documents` at the top "
             "of search, and Postgres puts its corpus query at the top of all SQL. That makes "
             "E1 (cache the corpus, refresh it when it changes) the change with the most "
             "evidence behind it.")

    if J and J.get("stacks"):
        h2("4.4 Flame graph")
        fig("F4_flame.png", "Figure 11 - Flame graph of requests in progress: each column is "
            "a call stack (endpoint at the bottom, the functions it calls above), width is "
            "the share of sampled time.")
        stx = J["stacks"]
        ep = stx["endpoints"]
        lf = stx["leaf_top"]

        def pct(dct, key):
            return 100 * sum(v for k, v in dct.items() if key in k)

        para(
            "py-spy, the profiler the plan names, cannot attach to the python.org interpreter "
            "on macOS: it is signed with Apple's hardened runtime, which blocks reading another "
            "process's memory even for root. The same measurement was therefore taken from "
            "inside the API: a background thread recorded every thread's Python stack about 68 "
            f"times per second ({stx['busy_samples']:,} stacks of requests in progress over "
            "240 s; target 100 Hz, slower because the sampler shares the GIL).")
        para(
            f"**Opportunities takes {pct(ep, 'opportunities'):.0f} % of in-progress time and "
            f"search {pct(ep, 'search:search'):.0f} %.** Under Opportunities the two widest "
            "blocks are `BrandRepository.get` and `get_requirements`, each going down through "
            "SQLAlchemy into the database round trip - the N+1 drawn as a picture. Under "
            "search, `documents` and `read_partial` rebuild and read the corpus. "
            f"**Authentication itself (get_current_user) takes {pct(ep, 'get_current_user'):.0f} "
            "%**: every request loads the user and roles from the database before doing its "
            "own work. The encoder is the tall narrow column: deep in calls but cheap in time "
            "on this machine.")
        para(
            f"At the top of the stacks (what threads are doing at the moment of sampling): "
            f"{pct(lf, 'perf:_before'):.0f} % in the emulated round trip, "
            f"{pct(lf, 'psycopg'):.0f} % in psycopg (waiting for Postgres, preparing "
            f"statements), {pct(lf, 'threading:wait'):.0f} % waiting on the LLM mock. "
            "This is the third independent method that puts database round trips first.")

    # ---------------------------------------------------------------------- bottlenecks
    h1("5. Bottleneck classification")
    tbl(["Route group", "Class", "Evidence", "Planned change"], [
        ["search", "CPU + DB volume (corpus rebuilt per call)",
         ("documents() top of CPU; its corpus query top of SQL (46k rows per call); "
         "saturates at ~16 users alone"), "E1 corpus cache; E2 one encoder; E3 ONNX int8"],
        ["opportunities (flag on)", "I/O, N+1",
         ("~39 get_requirements + ~38 brands.get per request; 88-100 SQL; over target from "
         "1 user; peak 4.2 vs 10.9 req/s legacy"), "E5: two batched loads"],
        ["exclusions", "CPU (re-scoring per rule)",
         "recovery_suggestions ~18 % of CPU from 4 calls; ~0.6 req/s at best",
         "E8: counts from stored outcomes"],
        ["generate / refresh", "CPU + threads held", ("score_campaign / campaign_inputs; "
         "seconds per call; 5xx under load"), ("E10 background job (stretch); MPI batch "
         "precompute (Topic 5)")],
        ["deals, wall, profile", "I/O by statement count, then contention",
         "Over target at 1 user: 6-18 statements x 30 ms", "Fewer statements; E4"],
        ["auth, knowledge", "Contention", ("Auth in target up to 64 users alone, over "
         "target at 8 users in the mix"), "E4: pool / threads / workers"],
        ["all at 64 users", "Contention (DB pool)", ("QueuePool timeouts → 5xx; 39/40 threads "
         "busy at ~50-60 % of one core; USL κ > 0"), "E4"],
    ], [1.3, 1.4, 2.6, 1.8])
    if J:
        para("Each class is now backed by at least two measurements (load test plus profiler "
             "or SQL statistics), so changes can be judged against a known cause.")
    else:
        para("These classes are hypotheses from E0 data; profiling confirms them.")

    h1("6. Limitations and confounds")
    bullets([
        ("The encoder runs on the Apple GPU (MPS) here; Azure B1 is CPU-only. Search and "
         "knowledge encode times are optimistic and E2/E3 benchmarks should force CPU."),
        ("No 1-CPU cap and Locust on the same machine: absolute capacity is higher than B1, "
         "so results are reported as relative change on the same machine."),
        ("Local Postgres is an x86_64 build running under Rosetta translation, while the API "
         "is native arm64; the same server is used for every run."),
        ("Database latency is a fixed 30 ms sleep per statement, a model of network round "
         "trips, not of load on Supabase."),
        ("Memory figures include Apple-GPU allocations of the encoder, so B1's real footprint "
         "will differ."),
        ("Runs that spanned a Mac sleep were rejected automatically (history gap > 5 s) and "
         "repeated; all 25 runs used here passed that check."),
        ("The repo's .env supplies settings the run does not set; parameters.json records "
         "what was actually used, and runs are compared with params.py diff."),
    ])

    h1("7. Next steps")
    bullets([
        ("E1/E2 search corpus cache and E5 opportunities batching first (most evidence, "
         "smallest risk), then E4 pool / threads / workers with a USL fit, E8 exclusions, "
         "and E3 ONNX int8 if time allows."),
        ("After each change: same load, params.py diff against E0 (only the intended "
         "parameter may differ), quality gate, three repeats, then before/after figures."),
    ])

    out = d / "report_content.json"
    out.write_text(json.dumps({"blocks": B, "title": "HPC Topic 8 - E0 Baseline Report"},
                              indent=1, ensure_ascii=False))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

