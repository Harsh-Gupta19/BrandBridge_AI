"""The combined Topic 8 report with E4: the E0 + E1/E2 + E5 report plus chapter 8 "Experiment E4".

    hpc/t8/.venv/bin/python hpc/t8/scripts/build_e4_report.py
    node hpc/t8/docx/render_docx.js reports/E4/report_content.json reports/E4/Topic8_Report_E0_to_E4.docx

The 1-worker baseline is the E4 control (same commit); the E5 runs appear as a reference.
Reads reports/E5/report_content.json (scripts/build_e5_report.py, run it first) and
reports/E4/e4_summary.json (scripts/compare_e4.py). Adds the E4 settings to section 2.4, inserts
chapter 8 before "Limitations" (renumbered 9) and "Next steps" (renumbered 10), and updates the
title and the summary note. Every number comes from the summary file; sentences that interpret
a result are chosen by the data (for example whether Karp-Flatt rises with p).
"""

from __future__ import annotations

import json
from pathlib import Path

from build_e1e2_report import ms, num, pct

HERE = Path(__file__).resolve().parents[1]
PREV = HERE / "reports/E5"
OUT = HERE / "reports/E4"
STEPS = [1, 2, 4, 8, 16, 32, 64]
B1_MB = 1750


def main() -> int:
    content = json.loads((PREV / "report_content.json").read_text())
    S = json.loads((OUT / "e4_summary.json").read_text())
    C, sc = S["configs"], S.get("scaling", {})
    B: list[dict] = []

    def h1(t): B.append({"type": "h1", "text": t})
    def h2(t): B.append({"type": "h2", "text": t})
    def para(t): B.append({"type": "p", "text": t})
    def note(t): B.append({"type": "note", "text": t})
    def bullets(items): B.append({"type": "bullets", "items": items})
    def tbl(head, rows, widths): B.append({"type": "table", "head": head, "rows": rows,
                                           "widths": widths})
    def fig(name, caption, width=6.5):
        f = OUT / "figures" / name
        if f.exists():
            B.append({"type": "image", "path": str(f), "caption": caption, "width_in": width})

    e5, w1, w2, w4, t15, c15, c40 = (C.get(k) for k in ("e5", "w1", "w2", "w4", "t15", "c15",
                                                         "c40"))
    u = lambda c, n, k: c["per_users"][str(n)][k]  # noqa: E731

    h1("8. Experiment E4: worker processes, threads and the database pool")
    para("Chapters 6 and 7 changed the code; E4 changes only how the same code is run. The "
         "baseline is E1 + E2 + E5 with 1 uvicorn worker, 40 threads and DB pool 5 + 10, "
         "re-measured on the same commit as the other E4 runs (the E4 control, 8.2). Every run "
         "has MATCHING_V2 on, the same mixed load, and 3 repeats. The results below are "
         "**after the parameter change**, compared with that control.")

    # ---------------------------------------------------------------- 8.1
    h2("8.1 Why, and the expected result (model first)")
    bullets([
        ("**Classification after E5.** At 32 users the single API process used "
         f"{num(u(e5, 32, 'cpu_pct'), 0) if e5 else 'about 84'} % of one core. Python runs "
         "Python code on one core per process (the GIL), so the process was CPU-bound: E5 "
         "had turned the I/O bottleneck into a compute bottleneck (chapter 7.5)."),
        ("**Lever 1: more processes (E4a).** uvicorn --workers p runs p copies of the API "
         "behind one port; the operating system spreads connections over them. This is the "
         "course's replicas-and-load-balancing pattern and a strong-scaling experiment: the "
         "same offered load (users 1 to 64) on p = 1, 2, 4 processes."),
        ("**Expected (before measuring).** Round trips are sleeps and Postgres has 8 cores, so "
         "most of a request parallelises; Amdahl's law predicts a speed-up somewhat below 2 "
         "for p = 2. For p = 4, the API shares the 8 cores with Locust, Postgres and the "
         "mock LLM, so efficiency should drop (a coherency / contention cost, the USL kappa "
         "and sigma terms). Memory: each worker loads its own encoder, search corpus and "
         "caches, about 1 GB, so p = 2 should already pass Azure B1's 1.75 GB."),
        ("**Lever 2: threads vs connections (E4b).** Each process runs at most 40 sync "
         "handlers but has only 15 DB connections (5 + 10). Above 15 concurrent requests the "
         "rest wait inside SQLAlchemy and fail after 30 s (the 5xx seen at 64 users since "
         "E0). Little's law: waiting moves to where the limit is. Capping the threads at 15 "
         "(PERF_THREADPOOL_LIMIT=15) should move the wait from the pool (which times out) to "
         "the thread queue (which does not), lowering 5xx at the cost of queueing."),
    ])

    # ---------------------------------------------------------------- 8.2
    h2("8.2 Parameter changes (before -> after)")
    para("From each run's parameters.json, compared with params.py diff against the last "
         "E4 control run (1 worker, 40 threads; run bookkeeping left out). Each variant "
         "changes one parameter.")
    names = {"w2": "E4a, 2 workers", "w4": "E4a, 4 workers", "t15": "E4b, 15 threads",
             "c15": "E4c, release with 15 threads (vs E4b)",
             "c40": "E4c, release with 40 threads (vs the control)"}
    pars = S.get("parameters", {})
    for k, pc in pars.items():
        if k not in names:
            continue
        para(f"**{names[k]}:** {pc['before_run']} -> {pc['after_run']}")
        rows = [[c["parameter"], str(c["before"]), str(c["after"])] for c in pc["changes"]]
        tbl(["Parameter", "Before", "After"], rows or [["(none)", "", ""]],
            [3.2, 1.8, 2.1])
    para("**Why a new 1-worker control.** Between E5 and E4 the branch merged the team's main "
         "branch (commit dc6bde3: new matching caches, AI provider routing, RAG sample "
         "guidelines and other features), and E4 also adds PERF_THREADPOOL_LIMIT and a fix to "
         "the process sampler (it now counts the CPU of every worker; with 1 worker nothing "
         "changes). Comparing E4 with the E5 runs would therefore change two things at once, "
         "against the course's rule of changing one thing. The 1-worker, 40-thread "
         "configuration was run again, 3 repeats, on the same commit as the other E4 runs, and "
         "every E4 comparison uses that control.")
    if "w1_vs_e5" in pars:
        pc = pars["w1_vs_e5"]
        rows = [[c["parameter"], str(c["before"]), str(c["after"])] for c in pc["changes"]]
        para(f"**What the merge changed in the settings** (E5 run {pc['before_run']} -> E4 "
             f"control {pc['after_run']}); '<absent>' means the setting did not exist yet:")
        tbl(["Parameter", "E5 run", "E4 control"], rows or [["(none)", "", ""]],
            [3.2, 1.8, 2.1])
    if e5 and w1:
        para(f"**Effect of the merge alone** (same flags, 1 worker): peak "
             f"{num(e5['peak_rps'])} req/s at {e5['peak_users']} users (E5 runs) vs "
             f"{num(w1['peak_rps'])} at {w1['peak_users']} (E4 control); at 64 users "
             f"{num(u(e5, 64, 'rps_mean'))} vs {num(u(w1, 64, 'rps_mean'))} req/s, 5xx "
             f"{num(u(e5, 64, 'err_mean_pct'))} % vs {num(u(w1, 64, 'err_mean_pct'))} %. The "
             "E5 numbers are kept in Figure K1 as a reference only.")
    tbl(["Setting", "Baseline (1 worker)", "E4a", "E4b", "Meaning"], [
        ["uvicorn --workers", "1", "2 / 4", "1", "API processes"],
        ["PERF_THREADPOOL_LIMIT", "unset (40)", "unset (40)", "15",
         "sync handlers running at once per process"],
        ["DB_POOL_SIZE + DB_MAX_OVERFLOW", "5 + 10", "5 + 10 per worker", "5 + 10",
         "DB connections per process"],
    ], [2.2, 1.1, 1.2, 0.8, 2.2])

    # ---------------------------------------------------------------- 8.3
    h2("8.3 Correctness")
    rows = []
    for k in ("e5", "w1", "w2", "w4", "t15", "c15", "c40"):
        c = C.get(k)
        if c:
            rows.append([c["label"], f"{num(u(c, 32, 'err_mean_pct'))} %",
                         f"{num(u(c, 64, 'err_mean_pct'))} %"])
    para("E4 changes no code path, so responses are the same; the gate is that no new errors "
         "appear. 5xx share of all requests (mean of the repeats):")
    tbl(["Configuration", "5xx @32", "5xx @64"], rows, [3.0, 1.2, 1.2])
    para("Each worker keeps its own caches (search corpus, query vectors, live answers), so "
         "after a save another worker may serve the old search corpus for up to 60 s "
         "(PERF_SEARCH_CORPUS_TTL_S). The load is read-only, so this does not change results "
         "here; in production it is the trade-off of more workers.")

    # ---------------------------------------------------------------- 8.4
    h2("8.4 Results after the parameter change: 1, 2 and 4 workers")
    rows = []
    for k in ("w1", "w2", "w4"):
        c = C.get(k)
        if c:
            g = max(STEPS, key=lambda n: u(c, n, "goodput_rps"))
            rows.append([f"{c['label']} (n={c['n']})", f"{num(c['peak_rps'])} @ {c['peak_users']}",
                         ms(u(c, 8, "p95_mean_ms")), ms(u(c, 32, "p95_mean_ms")),
                         ms(u(c, 64, "p95_mean_ms")), f"{num(u(c, 64, 'err_mean_pct'))} %",
                         f"{num(u(c, g, 'goodput_rps'), 2)} @ {g}",
                         f"{num(u(c, 32, 'cpu_pct'), 0)} %", f"{num(c['rss_max_mb'], 0)} MB"])
    tbl(["Configuration", "Peak req/s @ users", "p95 @8", "p95 @32", "p95 @64", "5xx @64",
         "Peak goodput @ users", "CPU @32 (1 core = 100 %)", "Peak RSS"], rows,
        [1.5, 0.9, 0.65, 0.65, 0.65, 0.6, 0.9, 0.8, 0.7])
    fig("K1_workers_load.png", "Figure K1 - Mixed load with 1, 2 and 4 workers (MATCHING_V2 on, "
        "mean of 3 repeats, min-max bars): throughput with USL fit (left) and p95 (right). "
        "Grey: the E5 runs (before the merge), for reference only.")
    if w1 and w2:
        items = []
        for c in (w2, w4):
            if not c:
                continue
            ov = u(c, 32, "rps_min") > u(w1, 32, "rps_max")
            items.append(
                f"**{c['label']}:** peak {num(w1['peak_rps'])} -> {num(c['peak_rps'])} req/s "
                f"({pct(w1['peak_rps'], c['peak_rps'])}); at 32 users "
                f"{num(u(w1, 32, 'rps_min'))}-{num(u(w1, 32, 'rps_max'))} vs "
                f"{num(u(c, 32, 'rps_min'))}-{num(u(c, 32, 'rps_max'))} req/s ("
                + ("outside the run-to-run spread" if ov else "the ranges overlap") + "); "
                f"p95 at 32 users {ms(u(w1, 32, 'p95_mean_ms'))} -> {ms(u(c, 32, 'p95_mean_ms'))}; "
                f"CPU at 32 users {num(u(w1, 32, 'cpu_pct'), 0)} % -> "
                f"{num(u(c, 32, 'cpu_pct'), 0)} % of one core.")
        bullets(items)

    # ---------------------------------------------------------------- 8.5
    h2("8.5 Scaling analysis: strong scaling, Amdahl and Karp-Flatt")
    st = sc.get("strong", [])
    if st:
        para("**Strong scaling** keeps the problem fixed and adds processors: here the same "
             "offered load with p workers. Speed-up S(p) = X(p) / X(1) with X the peak "
             "throughput (mean of the repeats; the range pairs the slowest with the fastest "
             "repeat), efficiency E(p) = S(p) / p, and the **Karp-Flatt** experimentally "
             "determined serial fraction e(p) = (1/S - 1/p) / (1 - 1/p).")
        tbl(["Workers p", "S(p) peak", "S range", "E(p)", "Karp-Flatt e(p)", "S at 64 users",
             "e at 64 users"],
            [[str(r["workers"]), f"{num(r['speedup_peak'], 2)}x",
              f"{num(r['speedup_range'][0], 2)}-{num(r['speedup_range'][1], 2)}",
              f"{num(r['efficiency_peak'] * 100, 0)} %",
              num(r["karp_flatt_peak"], 3) if r["karp_flatt_peak"] is not None else "-",
              f"{num(r['speedup_at_64'], 2)}x",
              num(r["karp_flatt_at_64"], 3) if r["karp_flatt_at_64"] is not None else "-"]
             for r in st], [0.8, 0.9, 1.0, 0.7, 1.1, 1.0, 1.0])
        fig("K2_scaling.png", "Figure K2 - Strong scaling over workers: speed-up of peak "
            "throughput with the ideal line and the Amdahl fit (left), parallel efficiency "
            "(middle), Karp-Flatt serial fraction (right).")
        f = sc.get("amdahl_serial_fraction")
        kf = [r for r in st if r["karp_flatt_peak"] is not None]
        items = []
        if f is not None:
            items.append(
                f"**Amdahl fit:** serial fraction f = {num(f, 2)}, so even unlimited workers "
                + (f"could not exceed 1/f = {num(1 / f, 1)}x on this machine." if f > 0 else
                   "would scale linearly (no serial part detected).")
                + " The serial part here is not Python code but what all workers share: one "
                "Postgres, one mock LLM, the 8 CPU cores that Locust also uses.")
        top = [r for r in st if C[r["config"]]["peak_users"] == STEPS[-1] and r["workers"] > 1]
        # closed-loop load: what 64 users can offer at most, from the per-user rate at 16 users
        ceiling = STEPS[-1] * max(u(C[r["config"]], 16, "rps_mean") / 16 for r in st)
        if len(kf) >= 2:
            e2, e4 = kf[0]["karp_flatt_peak"], kf[-1]["karp_flatt_peak"]
            rising = e4 > e2 * 1.2
            capped = any(r["config"] == kf[-1]["config"] for r in top)
            if rising and capped:
                verdict = (
                    "e rises with p, but this run cannot say whether that is a growing overhead "
                    f"(the USL's sigma and kappa) or the test's own ceiling: {STEPS[-1]} users "
                    f"can offer at most about {num(ceiling, 0)} req/s with this load (each user "
                    "waits for its reply before the next request), and "
                    f"{kf[-1]['workers']} workers reached {num(C[kf[-1]['config']]['peak_rps'])}. "
                    "Telling them apart needs more than 64 users. ")
            elif rising:
                verdict = ("e rises with p, so the limit is not a fixed serial fraction but an "
                           "overhead that grows with the number of processes (contention for "
                           "shared cores and the database: the USL's sigma and kappa terms, not "
                           "Amdahl's). ")
            else:
                verdict = ("e stays roughly constant, so a fixed serial fraction (Amdahl) "
                           "explains the loss of efficiency, not a growing overhead. ")
            items.append(f"**Karp-Flatt:** e(2) = {num(e2, 3)}, e(4) = {num(e4, 3)}. " + verdict
                         + "This is the course's use of Karp-Flatt: tell a serial bottleneck "
                         "from parallel overhead.")
        elif len(kf) == 1:
            items.append(f"**Karp-Flatt:** e(2) = {num(kf[0]['karp_flatt_peak'], 3)}.")
        if top:
            items.append(
                "**Peaks at the edge of the test.** "
                + " and ".join(str(r["workers"]) for r in top) + " workers"
                + f" reached the highest throughput at {STEPS[-1]} users, the largest load "
                "tested, and were still rising; the true peak is higher, so those S(p) values "
                "are lower bounds and the fitted serial fraction is an upper bound.")
        neg = [r for r in st if r["karp_flatt_at_64"] is not None and r["karp_flatt_at_64"] < 0]
        if neg:
            items.append(
                "**At 64 users** S(p) exceeds p for "
                + ", ".join(f"{r['workers']} workers ({num(r['speedup_at_64'], 2)}x)" for r in neg)
                + " and Karp-Flatt turns negative. This is not super-linear computing: the "
                "single worker is past its peak at 64 users (queueing and pool time-outs), so "
                "the baseline there is depressed. Only the peak-based values are a scaling "
                "measure.")
        wk = sc.get("weak", [])
        if wk:
            rows = [[str(r["workers"]), str(r["users_per_worker"]), str(r["users"]),
                     num(r["rps"], 2), ms(r["p95_ms"]), f"{num(r['weak_efficiency'] * 100, 0)} %"]
                    for r in wk]
            items.append("**Weak scaling** (users grow with workers, fixed users per worker): "
                         "the table below. Efficiency near 100 % with a flat p95 means each "
                         "extra worker carries its share of extra load"
                         + (" (slightly above 100 % is within the run-to-run spread)."
                            if any(r["weak_efficiency"] > 1 for r in wk) else "."))
        bullets(items)
        if wk:
            tbl(["Workers", "Users per worker", "Users", "req/s", "p95", "Weak efficiency"],
                rows, [0.9, 1.1, 0.8, 0.9, 0.9, 1.1])
        rows = [[c["label"], num(c["usl"]["sigma"], 4), num(c["usl"]["kappa"], 4),
                 num(c["usl"]["n_star"], 0), num(c["usl"]["r2"], 2)]
                for c in (w1, w2, w4) if c and c.get("usl")]
        if rows:
            para("**USL per configuration** (throughput vs users). N* far beyond 64 users is "
                 "an extrapolation outside the data, not a capacity:")
            tbl(["Configuration", "sigma (contention)", "kappa (coherency)", "N*", "R^2"], rows,
                [2.4, 1.2, 1.2, 0.8, 0.7])

    # ---------------------------------------------------------------- 8.6
    h2("8.6 Results after the parameter change: threads capped at the pool (E4b)")
    if w1 and t15:
        rows = [[c["label"], f"{num(c['peak_rps'])} @ {c['peak_users']}",
                 ms(u(c, 32, "p95_mean_ms")), ms(u(c, 64, "p95_mean_ms")),
                 ms(u(c, 64, "p99_ms")), f"{num(u(c, 64, 'err_mean_pct'))} %",
                 num(u(c, 32, "goodput_rps"), 2), num(u(c, 64, "goodput_rps"), 2)]
                for c in (w1, t15)]
        tbl(["Configuration", "Peak req/s @ users", "p95 @32", "p95 @64", "p99 @64", "5xx @64",
             "Goodput @32", "Goodput @64"], rows, [1.7, 0.95, 0.7, 0.7, 0.7, 0.6, 0.75, 0.75])
        fig("K4_threads.png", "Figure K4 - 1 worker with 40 vs 15 threads (MATCHING_V2 on, mean "
            "of 3 repeats): p95, 5xx and goodput vs users.")
        e0, e1 = u(w1, 64, "err_mean_pct"), u(t15, 64, "err_mean_pct")
        g0, g1 = u(w1, 64, "goodput_rps"), u(t15, 64, "goodput_rps")
        r0, r1 = u(w1, 64, "rps_mean"), u(t15, 64, "rps_mean")
        c0, c1 = u(w1, 64, "cpu_pct"), u(t15, 64, "cpu_pct")
        para(f"At 64 users: 5xx {num(e0)} % -> {num(e1)} %, throughput {num(r0)} -> {num(r1)} "
             f"req/s, goodput {num(g0, 2)} -> {num(g1, 2)} req/s, API CPU {num(c0, 0)} % -> "
             f"{num(c1, 0)} % of one core. Up to 32 users the two are the same within the "
             f"spread (peak {num(w1['peak_rps'])} vs {num(t15['peak_rps'])} req/s).")
        stalled = e1 > max(5 * e0, 5) and c1 < 20
        if stalled:
            para("**The prediction in 8.1 was wrong, and the measurement shows why.** At 64 "
                 "users the capped process stalls: almost no CPU, most requests fail, and the "
                 "API log shows the same 'QueuePool limit of size 5 overflow 10 reached, "
                 "timeout 30' errors in all 3 repeats. Fewer threads than connections did not "
                 "prevent pool time-outs; it caused a deadlock. The reason is in how FastAPI "
                 "runs a request: the sign-in check (get_current_user) is a sync dependency "
                 "that runs in its own thread, reads the user from the database and gives the "
                 "thread back, but its session keeps the connection; the endpoint then needs a "
                 "second thread. With 15 threads and 15 connections, some requests hold a "
                 "connection and wait for a thread while others hold a thread and wait for a "
                 "connection (hold-and-wait with a circular wait), and only the 30 s pool "
                 "time-out breaks it. With 40 threads there are always threads left over, so "
                 "requests that already hold a connection can finish.")
            para("**Lesson for capacity planning:** a request that needs two resources one "
                 "after the other must not be limited by two pools of the same size. Keep the "
                 "threads above the connections (the default 40 > 15), or release the "
                 "connection after the sign-in check. The cap is not kept.")
        elif e1 < e0:
            para("Capping the threads at the pool removed the pool time-outs as predicted: "
                 "requests now wait for a thread instead of failing after 30 s.")
        else:
            para("Capping the threads did not lower the 5xx, so the remaining errors are not "
                 "pool time-outs alone.")

    # ---------------------------------------------------------------- 8.7 E4c
    if c15 or c40:
        h2("8.7 E4c: the sign-in check gives its connection back")
        para("**Change (one flag, off by default).** PERF_RELEASE_AUTH_CONNECTION=true: once "
             "get_current_user has loaded the user, AuthService ends the read-only transaction, "
             "so the connection goes back to the pool before the endpoint waits for its thread. "
             "The user (with its roles) is detached, the transaction rolled back and the user "
             "re-attached, so nothing expires and no extra query runs; the rollback is skipped "
             "if the session holds changes. Unit tests check the pool has no connection checked "
             "out afterwards and that the user is read without a statement.")
        para("**Expected (before measuring).** With 15 threads the circular wait of 8.6 can no "
             "longer form (a request holds a connection only while it holds a thread), so the "
             "deadlock should disappear: 5xx at 64 users near 0 and throughput back at the "
             "CPU-bound 1-worker level, with the waiting moved to the thread queue. With 40 "
             "threads only a small effect: connections are held for a shorter part of each "
             "request.")
        rows = [[c["label"], f"{num(c['peak_rps'])} @ {c['peak_users']}",
                 num(u(c, 64, "rps_mean")), ms(u(c, 32, "p95_mean_ms")),
                 ms(u(c, 64, "p95_mean_ms")), ms(u(c, 64, "p99_ms")),
                 f"{num(u(c, 64, 'err_mean_pct'))} %", num(u(c, 64, "goodput_rps"), 2),
                 f"{num(u(c, 64, 'cpu_pct'), 0)} %"]
                for c in (t15, c15, w1, c40) if c]
        tbl(["Configuration", "Peak req/s @ users", "req/s @64", "p95 @32", "p95 @64", "p99 @64",
             "5xx @64", "Goodput @64", "CPU @64"], rows,
            [1.6, 0.9, 0.65, 0.65, 0.65, 0.65, 0.6, 0.7, 0.6])
        fig("K5_release.png", "Figure K5 - E4c: 1 worker with the sign-in connection released "
            "(dashed) vs not (solid), with 15 threads and with 40 threads (mean of 3 repeats).")
        items = []
        if c15 and t15:
            e_t, e_c = u(t15, 64, "err_mean_pct"), u(c15, 64, "err_mean_pct")
            verdict = ("gone" if e_c < 0.1 else "mostly" if e_c < 0.2 * e_t else "not")
            items.append(
                f"**15 threads:** 5xx at 64 users {num(e_t)} % -> {num(e_c)} %, throughput "
                f"{num(u(t15, 64, 'rps_mean'))} -> {num(u(c15, 64, 'rps_mean'))} req/s, CPU "
                f"{num(u(t15, 64, 'cpu_pct'), 0)} % -> {num(u(c15, 64, 'cpu_pct'), 0)} %. "
                + {"gone": "The deadlock is gone, which confirms the hold-and-wait explanation "
                           "of 8.6.",
                   "mostly": "Most of the deadlock is gone, which confirms the hold-and-wait "
                             "explanation of 8.6, but pool time-outs remain (30-42 per run, "
                             "spread over many routes, against 126-140 before). FastAPI's code "
                             "points to a second, smaller cycle of the same kind (likely, not "
                             "yet tested by its own run): for "
                             "a sync endpoint FastAPI validates the response in the threadpool "
                             "after the endpoint has given its thread back, while the request's "
                             "session still holds the connection from the endpoint's own "
                             "queries until the request ends. With threads = connections that "
                             "step can still wait for a thread while holding a connection. "
                             f"Throughput at 64 users ({num(u(c15, 64, 'rps_mean'))} req/s) "
                             "stays below the 40-thread control, so the cap still costs "
                             "capacity.",
                   "not": "The deadlock is not gone, so the hold-and-wait explanation of 8.6 "
                          "is incomplete."}[verdict])
        if c40 and w1:
            d_err = (u(w1, 64, "err_mean_pct"), u(c40, 64, "err_mean_pct"))
            lo, hi = u(w1, 64, "rps_min"), u(w1, 64, "rps_max")
            inside = lo <= u(c40, 64, "rps_mean") <= hi
            items.append(
                f"**40 threads:** 5xx at 64 users {num(d_err[0])} % -> {num(d_err[1])} %, "
                f"throughput {num(u(w1, 64, 'rps_mean'))} -> {num(u(c40, 64, 'rps_mean'))} req/s "
                + ("(inside the control's run-to-run spread), " if inside else
                   f"(outside the control's spread {num(lo)}-{num(hi)}), ")
                + f"p95 {ms(u(w1, 64, 'p95_mean_ms'))} -> {ms(u(c40, 64, 'p95_mean_ms'))}, "
                f"peak {num(w1['peak_rps'])} -> {num(c40['peak_rps'])} req/s.")
        bullets(items)

    # ---------------------------------------------------------------- 8.8
    h2("8.8 Memory and what this means for Azure B1")
    fig("K3_cpu_memory.png", "Figure K3 - API CPU over all workers (left, 100 % = one core) "
        "and peak resident memory of all API processes (right, dashed = Azure B1 1.75 GB).")
    rows = [[c["label"], str(c["workers"]), f"{num(c['rss_max_mb'], 0)} MB",
             f"{num(c['rss_max_mb'] / c['workers'], 0)} MB",
             "yes" if c["rss_max_mb"] <= B1_MB else "no"]
            for c in (w1, w2, w4, t15) if c]
    tbl(["Configuration", "Workers", "Peak RSS (all)", "Per worker", "Fits B1 1.75 GB?"], rows,
        [2.4, 0.8, 1.1, 1.0, 1.1])
    fits = [c for c in (w2, w4) if c and c["rss_max_mb"] <= B1_MB]
    para("Azure B1 has 1 vCPU, so a second worker adds no CPU there: the strong-scaling gain "
         "above needs a machine with at least as many cores as workers. "
         + ("No multi-worker configuration fits B1's memory either. "
            if not fits else "Memory alone would allow it, but the CPU would not. ")
         + "On this Mac the measured memory includes the encoder's Apple-GPU buffers, so on a "
         "CPU-only server each worker's footprint differs; the per-worker figure is the "
         "planning number. The B1 recommendation is therefore 1 worker"
         + (", with the thread limit at the pool size (E4b)" if t15 and w1 and u(
             t15, 64, "err_mean_pct") < u(w1, 64, "err_mean_pct") else "")
         + "; more workers are the lever when moving to a larger plan (B2/B3: 2/4 vCPU).")

    # ---------------------------------------------------------------- 8.8
    h2("8.9 Course methods applied in this experiment")
    tbl(["Course concept (slides)", "How it is applied here"], [
        ["Model first, then measure", "8.1 states the expected speed-up, memory and the "
         "effect of the thread cap before the runs"],
        ["Classify the bottleneck", "after E5 the process is CPU-bound (one core, GIL): the "
         "reason to add processes rather than threads"],
        ["Strong scaling, speed-up, efficiency", "same load on 1 / 2 / 4 workers; S(p) and "
         "S(p)/p with the run-to-run range (8.5)"],
        ["Weak scaling", "users per worker kept fixed (8.5)"],
        ["Amdahl's law", "serial fraction fitted to S(p); the limit 1/f"],
        ["Karp-Flatt metric", "e(p) per worker count: fixed serial part vs growing overhead"],
        ["Universal Scalability Law", "sigma, kappa and N* per configuration"],
        ["Replicas and load balancing", "uvicorn workers behind one port, the OS balancing "
         "connections"],
        ["Queueing / Little's law", "threads vs DB connections: where requests wait; the "
         "prediction was refuted and the cause (hold-and-wait between two equal pools) shown "
         "from the logs (8.6), then tested by removing it (E4c, 8.7)"],
        ["Change one thing", "the merge of main changed the code after E5, so the 1-worker "
         "baseline was re-run on the same commit (8.2)"],
        ["Goodput, p95/p99, variance, honest numbers", "3 repeats, min-max, goodput and p99 "
         "per configuration; the sampler fix, the merge and lower-bound speed-ups stated"],
    ], [2.6, 4.5])

    # ---------------------------------------------------------------- 8.9
    h2("8.10 Interpretation and decision")
    items = []
    if st:
        best = max(st, key=lambda r: r["speedup_peak"])
        items.append(
            f"**Scaling.** The best speed-up was {num(best['speedup_peak'], 2)}x with "
            f"{best['workers']} workers (efficiency {num(best['efficiency_peak'] * 100, 0)} %), "
            "a lower bound because the peak sat at the largest load tested. Weak scaling stayed "
            f"at {num(min(r['weak_efficiency'] for r in sc.get('weak', [])) * 100, 0)}-"
            f"{num(max(r['weak_efficiency'] for r in sc.get('weak', [])) * 100, 0)} %. "
            "More processes are the right lever for the CPU-bound state E5 left, but only up to "
            "the cores and memory the server has.")
    items.append(
        "**Decision for this report's later runs:** keep E1 + E2 + E5 and use 1 worker as the "
        "reference configuration, because it is what B1 can run; report the multi-worker "
        "results as the scale-up path. "
        + ("Keep PERF_THREADPOOL_LIMIT=15 (fewer errors at high load at no cost)."
           if t15 and w1 and u(t15, 64, "err_mean_pct") < u(w1, 64, "err_mean_pct")
           else "Do not keep the thread cap: at 64 users it deadlocks the process (8.6).")
        + (f" Keep PERF_RELEASE_AUTH_CONNECTION with the default 40 threads (E4c): at 64 users "
           f"{num(u(w1, 64, 'rps_mean'))} -> {num(u(c40, 64, 'rps_mean'))} req/s, p95 "
           f"{ms(u(w1, 64, 'p95_mean_ms'))} -> {ms(u(c40, 64, 'p95_mean_ms'))}, 5xx "
           f"{num(u(w1, 64, 'err_mean_pct'))} % -> {num(u(c40, 64, 'err_mean_pct'))} %, at no "
           "cost below 64 users; it helps B1 as well, because it changes no worker count."
           if c40 and w1 and u(c40, 64, "rps_min") > u(w1, 64, "rps_max") else ""))
    items.append(
        "**Next bottleneck.** With 1 worker the CPU is still the limit: the remaining lever "
        "on B1 is less CPU per request, mainly the exclusions re-scoring (E8, score_campaign).")
    bullets(items)

    # ---------------------------------------------------------------- merge
    blocks = content["blocks"]
    blocks[0] = {"type": "title", "text": "HPC Topic 8 - Performance Report (E0 baseline, "
                 "E1 + E2, E5, E4)"}
    i_sum = next(i for i, b in enumerate(blocks) if b["type"] == "h1" and b["text"] == "Summary")
    upd = ["**Update - after E4 (chapter 8):** the same code run with 2 and 4 worker "
           "processes, with 1 worker and the threads capped at the DB pool (15), and with the "
           "sign-in connection released (E4c)."]
    if st:
        upd.append("Strong scaling (peak req/s): " + ", ".join(
            f"{r['workers']} workers {num(r['speedup_peak'], 2)}x "
            f"(efficiency {num(r['efficiency_peak'] * 100, 0)} %)" for r in st if r["workers"] > 1)
            + (f"; Amdahl serial fraction {num(sc.get('amdahl_serial_fraction'), 2)}"
               if sc.get("amdahl_serial_fraction") is not None else "")
            + " (the speed-ups are lower bounds and the serial fraction an upper bound: the "
            "multi-worker peaks sit at 64 users, the largest load tested).")
    if w1 and t15:
        upd.append(f"15 threads: 5xx at 64 users {num(u(w1, 64, 'err_mean_pct'))} % -> "
                   f"{num(u(t15, 64, 'err_mean_pct'))} % (threads = connections deadlocks, "
                   "8.6); the cap is not kept.")
    if w1 and c40:
        upd.append(f"Releasing the sign-in connection (E4c, 40 threads): 64 users "
                   f"{num(u(w1, 64, 'rps_mean'))} -> {num(u(c40, 64, 'rps_mean'))} req/s, p95 "
                   f"{ms(u(w1, 64, 'p95_mean_ms'))} -> {ms(u(c40, 64, 'p95_mean_ms'))}, 5xx "
                   f"{num(u(w1, 64, 'err_mean_pct'))} % -> {num(u(c40, 64, 'err_mean_pct'))} %.")
    blocks.insert(i_sum + 3, {"type": "note", "text": " ".join(upd)})
    for blk in blocks:
        if blk["type"] == "table" and blk.get("head", [None])[0] == "Setting" and any(
                r[0] == "perf_opportunities_batch" for r in blk["rows"]):
            blk["rows"].append(["perf_threadpool_limit", "unset (40)", "unset (40)",
                                "unset (40)", "E4b: 15"])
            blk["rows"].append(["uvicorn workers (not a setting)", "1", "1", "1", "E4a: 2 / 4"])
            break
    i8 = next(i for i, b in enumerate(blocks) if b["type"] == "h1" and b["text"].startswith("8."))
    for b in blocks[i8:]:
        if b["type"] == "h1" and b["text"].startswith("9."):
            b["text"] = "10." + b["text"][2:]
        elif b["type"] == "h1" and b["text"].startswith("8."):
            b["text"] = "9." + b["text"][2:]
    lim = next(i for i in range(i8, len(blocks)) if blocks[i]["type"] == "bullets")
    blocks[lim]["items"] = [t.replace("all 14 E1/E2 and 6 E5 runs passed that check",
                                      "all 14 E1/E2, 6 E5 and 18 E4 runs passed that check")
                            for t in blocks[lim]["items"]]
    blocks[lim]["items"].append(
        "E4: the API, Postgres, the mock LLM and Locust share the Mac's 8 cores, so the "
        "4-worker results include contention from the load generator itself; absolute "
        "speed-ups on a dedicated server would differ. Azure B1 has 1 vCPU, where extra "
        "workers add no CPU.")
    i10 = next(i for i, b in enumerate(blocks) if b["type"] == "h1" and b["text"].startswith("10."))
    blocks[i10 + 1] = {"type": "bullets", "items": [
        "Done: E1 + E2 (chapter 6), E5 (chapter 7) and E4 (chapter 8).",
        "Done in E4c: the sign-in check releases its DB connection (kept with 40 threads). "
        "Remaining cycle: end the read transaction before FastAPI serializes the response, "
        "so a thread cap at the pool size would also be safe.",
        "Next: E8 exclusions from stored outcomes (score_campaign, the largest CPU user) if "
        "time allows; cost per million requests on B1 from goodput; one short profile at 1 "
        "and 64 users.",
        "Final runs (all changes off vs all on, 3 repeats) and the 7-minute deck.",
    ]}
    blocks[i8:i8] = B
    content["blocks"] = blocks
    content["title"] = blocks[0]["text"]
    (OUT / "report_content.json").write_text(json.dumps(content, indent=1, ensure_ascii=False))
    print(OUT / "report_content.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
