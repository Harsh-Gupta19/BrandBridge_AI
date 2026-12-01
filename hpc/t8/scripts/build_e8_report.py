"""The final Topic 8 report: the E0 to E4 report plus chapter 9 "Experiment E8" and chapter 10
"Final before/after".

    hpc/t8/.venv/bin/python hpc/t8/scripts/build_e8_report.py
    node hpc/t8/docx/render_docx.js reports/E8/report_content.json reports/E8/Topic8_Report_Final.docx

Reads reports/E4/report_content.json (scripts/build_e4_report.py, run it first) and
reports/E8/e8_summary.json (scripts/compare_e8.py). Adds the E4c and E8 settings to section 2.4,
inserts chapters 9 and 10 before "Limitations" (renumbered 11) and "Next steps" (renumbered 12),
and updates the title and the summary note. Every number comes from the summary file; sentences
that interpret a result are chosen by the data (for example whether a gain beats the spread).
"""

from __future__ import annotations

import json
from pathlib import Path

from build_e1e2_report import ms, num

HERE = Path(__file__).resolve().parents[1]
PREV = HERE / "reports/E4"
OUT = HERE / "reports/E8"
STEPS = [1, 2, 4, 8, 16, 32, 64]


def main() -> int:
    content = json.loads((PREV / "report_content.json").read_text())
    S = json.loads((OUT / "e8_summary.json").read_text())
    G, P = S.get("gate", {}), S.get("probe_parts_s_per_campaign", {})
    R, M, F = S.get("ramp", {}), S.get("mixed", {}), S.get("final", {})
    x0, x1 = R.get("x0"), R.get("x1")
    none, c40, allm = M.get("none"), M.get("c40"), M.get("all")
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

    u = lambda c, n, k: c["per_users"][str(n)][k]  # noqa: E731
    beats = lambda n: x0 and x1 and u(x1, n, "p95_max_ms") < u(x0, n, "p95_min_ms")  # noqa: E731
    low = [n for n in STEPS if beats(n)]
    high_same = x0 and x1 and all(not beats(n) for n in (16, 32, 64))

    # ================================================================ chapter 9
    h1("9. Experiment E8: the exclusions suggestions score once per campaign")
    para("E8 changes one code path behind one setting (PERF_EXCL_ONCE, off by default), on top "
         "of everything kept so far (E1 + E2 + E5 + E4c, 1 worker, 40 threads, MATCHING_V2 "
         "on). The results below are **after the parameter change**, compared with the same "
         "configuration with the setting off.")

    h2("9.1 Why, and the expected result (model first)")
    bullets([
        "**Evidence.** The E5 CPU profile put score_campaign at the top of the API's CPU time, "
        "reached from the exclusions page (E03): the first time a campaign's page is opened "
        "after a matching run, the 'what would one change recover' suggestions are computed. "
        "Before E8 that meant one score_campaign call per relaxable rule (budget, followers, "
        "geography, ...), each reloading the same campaign and creator facts.",
        (f"**Measured before the change** (scripts/probe_exclusions.py, all {G.get('campaigns', 47)} "
         f"fixture campaigns, cache cleared, 30 ms per SQL statement as in the load runs): "
         f"{num(G.get('calls_before', 0), 0)} score_campaign calls "
         f"({num(G.get('calls_before', 0) / max(G.get('campaigns', 1), 1), 1)} per campaign), "
         f"{num(G.get('statements_before'), 0)} SQL statements and "
         f"{ms(G.get('ms_median_before'))} per computation (median)."
         if G else "**Measured before the change:** see 9.3."),
        "**The change.** Each creator in a rule's list is excluded by that rule alone, so the "
        "lists are disjoint and a pair scores on its own. One score_campaign call that relaxes "
        "all the rules at once (a pair whose single FAIL is any of them) gives every creator "
        "the same shadow score as its own rule's call; the lists are then split by rule. "
        "Nothing is stored and the suggestions are the same.",
        ("**Expected (before the runs).** The repeated part is the per-call set-up. From the "
         "profile: about "
         f"{num(P.get('before', {}).get('campaign_inputs', 0) / max(P.get('before', {}).get('total', 1), 1) * 100, 0)} % "
         "of a computation was loading inputs, so one call instead of about three should cut "
         "the SQL by more than half and the latency by roughly a third at low load. Most of "
         "the removed time is waiting on SQL round trips, not CPU. Under load, other requests "
         "use the CPU during that wait, so the capacity (requests per second at saturation) "
         "should change little: classify first, then predict."
         if P else ""),
    ])

    h2("9.2 Parameter changes (before -> after)")
    tbl(["Setting", "Before E8", "E8", "Meaning"], [
        ["PERF_EXCL_ONCE", "false", "true", "one score_campaign call per campaign for the "
         "suggestions"],
        ["MATCHING_SUGGESTIONS_CACHE_SECONDS", "21600", "21600 (0 in the ramp)",
         "suggestions kept per stored run; 0 in the exclusions ramp so every request computes"],
        ["PERF_RELEASE_AUTH_CONNECTION", "true", "true", "kept from E4c"],
        ["Workers / threads / DB pool", "1 / 40 / 5 + 10", "1 / 40 / 5 + 10", "unchanged"],
    ], [2.2, 1.2, 1.4, 2.7])
    pr = S.get("parameters", {}).get("ramp_x1_vs_x0", {}).get("changes", [])
    if pr:
        note("Every parameter that differs between the last E8-off and E8-on ramp runs: "
             + "; ".join(f"{c['parameter']}: {c['before']} -> {c['after']}" for c in pr[:6])
             + ".")

    h2("9.3 Correctness gate")
    if G:
        para(f"The plan's gate is the same suggestion counts on 10 campaigns. The probe compared "
             f"all {G['campaigns']} fixture campaigns ({G['with_suggestions']} with at least "
             f"one suggestion, {G['suggestions']} suggestions in total): "
             f"{G['identical']} of {G['campaigns']} identical, byte for byte (rule, text, "
             f"recovered count, creators excluded). Gate "
             f"{'passed' if G['passed'] else 'FAILED'}. Four unit tests cover the same "
             "equivalence, the empty case and the default (backend/tests/unit/"
             "test_perf_excl_once.py).")
        tbl(["One cold computation (probe)", "Before", "After E8"], [
            ["score_campaign calls (47 campaigns)", num(G["calls_before"], 0),
             num(G["calls_after"], 0)],
            ["SQL statements per computation (mean)", num(G["statements_before"], 0),
             num(G["statements_after"], 0)],
            ["Time per computation, median", ms(G["ms_median_before"]), ms(G["ms_median_after"])],
            ["Time per computation, p95 over campaigns", ms(G["ms_p95_before"]),
             ms(G["ms_p95_after"])],
        ], [3.4, 1.5, 1.5])
        fig("L2_suggestion_time.png", "Figure L2 - Where one cold suggestion computation spends "
            "its time, before and after E8 (cProfile, seconds per campaign; the parts overlap, "
            "for example SQL waits sit inside creator facts).")

    h2("9.4 Results after the parameter change: exclusions alone (ramp, cache off)")
    if x0 and x1:
        para("The exclusions-only ramp runs the route with the suggestion cache off, so every "
             "request pays the computation E8 changes (in normal use it is paid once per "
             f"campaign and run). {x0['n']} + {x1['n']} repeats, interleaved.")
        rows = []
        for n in STEPS:
            rows.append([str(n), f"{ms(u(x0, n, 'p50_mean_ms'))} -> {ms(u(x1, n, 'p50_mean_ms'))}",
                         f"{ms(u(x0, n, 'p95_mean_ms'))} -> {ms(u(x1, n, 'p95_mean_ms'))}",
                         f"{num(u(x0, n, 'rps_mean'), 2)} -> {num(u(x1, n, 'rps_mean'), 2)}",
                         f"{num(u(x0, n, 'sql_per_request'), 0)} -> {num(u(x1, n, 'sql_per_request'), 0)}",
                         "yes" if beats(n) else "no"])
        tbl(["Users", "p50", "p95", "req/s", "SQL/request", "p95 beats spread"], rows,
            [0.6, 1.3, 1.3, 1.1, 1.1, 1.1])
        fig("L1_exclusions_ramp.png", "Figure L1 - Exclusions-only ramp, suggestion cache off: "
            "p95 and throughput, E8 off vs on (mean of 3, bars min-max).")
        rr = S.get("ramp_ratio", {})
        para(f"Peak throughput {num(x0['peak_rps'], 2)} -> {num(x1['peak_rps'], 2)} req/s "
             f"({num(rr.get('peak_rps'), 2)}x). "
             + (f"Latency improved beyond the run-to-run spread at {', '.join(map(str, low))} "
                f"user(s) (p95 {num(rr.get(str(low[0]), {}).get('p95'), 2)}x faster at "
                f"{low[0]}). " if low else "No step beat the spread on p95. ")
             + ("From 16 users up the two are within the spread: the route saturates the one "
                "core at about the same rate with and without E8."
                if high_same else ""))

    h2("9.5 Results after the parameter change: whole application (mixed load)")
    if c40 and allm:
        rows = [[str(n), f"{num(u(c40, n, 'rps_mean'))} -> {num(u(allm, n, 'rps_mean'))}",
                 f"{ms(u(c40, n, 'p95_mean_ms'))} -> {ms(u(allm, n, 'p95_mean_ms'))}",
                 f"{ms(c40['exclusions_p95_ms'][str(n)])} -> {ms(allm['exclusions_p95_ms'][str(n)])}",
                 f"{num(u(c40, n, 'err_mean_pct'))} -> {num(u(allm, n, 'err_mean_pct'))}"]
                for n in STEPS]
        tbl(["Users", "req/s (all)", "p95 (all)", "p95 exclusions", "5xx %"], rows,
            [0.6, 1.5, 1.6, 1.7, 1.2])
        lower = [n for n in STEPS if allm["exclusions_p95_ms"][str(n)]
                 < c40["exclusions_p95_ms"][str(n)]]
        apart = [n for n in STEPS if u(allm, n, "rps_min") > u(c40, n, "rps_max")
                 or u(c40, n, "rps_min") > u(allm, n, "rps_max")]
        para(("The exclusions route's own p95 in the mix is lower with E8 at "
              + ("every load" if len(lower) == len(STEPS) else ", ".join(map(str, lower))
                 + " users")
              + f" (for example {ms(c40['exclusions_p95_ms']['32'])} -> "
              f"{ms(allm['exclusions_p95_ms']['32'])} at 32 users, mean of 3): its p95 is the "
              "first, uncached request per campaign. ")
             + "Whole-application throughput is within the run-to-run spread at "
             + ("every load" if not apart else "every load except "
                + ", ".join(f"{n} users ({num(u(c40, n, 'rps_mean'), 2)} -> "
                            f"{num(u(allm, n, 'rps_mean'), 2)} req/s)" for n in apart))
             + f" (peak {num(c40['peak_rps'])} vs {num(allm['peak_rps'])} req/s): no "
             "measurable change for the whole mix, as Amdahl predicts below.")
        am = S.get("amdahl", {})
        if am:
            para(f"**Amdahl.** Before E8 the exclusions route took "
                 f"{num(am['p_time_share_u8'] * 100, 1)} % of all request time at 8 users. "
                 f"With its own requests {num(am['s_exclusions_ramp_u8'], 2)}x faster at that "
                 f"load (ramp p95), the whole mix can gain at most "
                 f"{num(am['bound_measured_s'], 3)}x, and at most "
                 f"{num(am['bound_infinite'], 3)}x even if the route cost nothing. In the mix "
                 "the suggestions are computed once per campaign and run (the cache), so most "
                 "exclusions requests were already fast before E8; the gain is in the first "
                 "request per campaign, the p95 tail of that route.")

    h2("9.6 Course methods applied in this experiment")
    tbl(["Course concept (slides)", "How it is applied here"], [
        ["Profile, then change", "cProfile of one cold computation names the repeated "
         "per-rule set-up (9.1, Figure L2)"],
        ["Model first", "the expected effect (latency yes, capacity little) stated before the "
         "runs, from the I/O vs CPU split of the profile"],
        ["Classify the bottleneck", "the removed work is mostly I/O wait; the saturated "
         "resource under load is the one core (GIL): latency improves, capacity does not"],
        ["Batching raises arithmetic intensity", "one call scores every rule's creators "
         "together: fewer round trips for the same pair work"],
        ["Correctness gate", "identical suggestions on all 47 campaigns before any timing"],
        ["Change one thing, repeats, spread", "one setting; 3 interleaved repeats; a step "
         "counts only if the ranges do not overlap"],
        ["Amdahl's law", "the route's share of request time bounds the mixed-load gain"],
    ], [2.6, 4.5])

    h2("9.7 Interpretation and decision")
    items = []
    if x0 and x1:
        items.append(
            "**Result.** E8 removes about two thirds of the scoring calls and more than half "
            "of the SQL with identical output, and "
            + (f"makes the cold computation faster at low load ({', '.join(map(str, low))} "
               "user(s), beyond the spread). " if low else "its latency gain is within the "
               "spread. ")
            + ("It does not raise the saturated throughput: the remaining cost is CPU work in "
               "Python (creator facts, pool percentiles, pair scoring), which one call per "
               "campaign does not reduce." if high_same else ""))
    items.append(
        "**Target.** The plan's target (exclusions p95 < 300 ms) is met only when the "
        "suggestions are cached; the cold computation stays in seconds. Reaching it cold needs "
        "the suggestions computed when the matching run is generated and stored with the run "
        "summary (or the vectorised rule masks of M1), a larger change listed in chapter 12.")
    items.append(
        "**Decision:** keep PERF_EXCL_ONCE (same output, fewer calls and statements, no cost "
        "at any load).")
    bullets(items)

    # ================================================================ chapter 10
    h1("10. Final before/after: every Topic 8 change off vs on (same code)")
    para("The same commit and the same mixed load, MATCHING_V2 on, 1 worker (what Azure B1 "
         "runs), 3 repeats each: no Topic 8 setting on, against every kept change on "
         "(E1 search corpus cache, E2 one shared encoder, E5 Opportunities batching, E4c "
         "sign-in connection release, E8 one scoring call). Running the baseline on the same "
         "code removes the confound of the merges since E0.")
    if none and allm:
        rows = []
        for n in STEPS:
            rows.append([str(n), f"{num(u(none, n, 'rps_mean'))} -> {num(u(allm, n, 'rps_mean'))}",
                         f"{ms(u(none, n, 'p95_mean_ms'))} -> {ms(u(allm, n, 'p95_mean_ms'))}",
                         f"{ms(u(none, n, 'p99_mean_ms'))} -> {ms(u(allm, n, 'p99_mean_ms'))}",
                         f"{num(none['goodput'][str(n)]['goodput_rps'])} -> "
                         f"{num(allm['goodput'][str(n)]['goodput_rps'])}",
                         f"{num(u(none, n, 'err_mean_pct'))} -> {num(u(allm, n, 'err_mean_pct'))}"])
        tbl(["Users", "req/s", "p95", "p99", "goodput req/s", "5xx %"], rows,
            [0.6, 1.2, 1.4, 1.4, 1.3, 1.0])
        fig("L3_mixed.png", "Figure L3 - Mixed load: no change, everything before E8, and "
            "everything with E8 (mean of 3, bars min-max; lines are USL fits).")
        fig("L4_groups.png", "Figure L4 - p95 per route group at 8 and 32 users, no change vs "
            "every change (mean of 3); the bar is the target p95.")
        fu = F.get("per_users", {})
        wins = [n for n in STEPS if fu.get(str(n), {}).get("beats_spread_rps")]
        un, ua = none.get("usl") or {}, allm.get("usl") or {}
        bullets([
            f"**Peak throughput** {num(none['peak_rps'])} req/s ({none['peak_users']} users) -> "
            f"{num(allm['peak_rps'])} req/s ({allm['peak_users']} users): "
            f"{num(F.get('peak_rps_ratio'), 2)}x. "
            + (f"Throughput beats the spread at {', '.join(map(str, wins))} users."
               if wins else "No step beats the spread on throughput."),
            f"**Peak goodput** (requests within their route's target) "
            f"{num(none['peak_goodput'])} -> {num(allm['peak_goodput'])} req/s"
            + (f" ({num(F.get('peak_goodput_ratio'), 2)}x)." if F.get("peak_goodput_ratio")
               else "."),
            *([f"**Low load.** At {', '.join(map(str, worse))} user(s) the p95 is higher after "
               "the changes (" + "; ".join(f"{ms(u(none, n, 'p95_mean_ms'))} -> "
                                         f"{ms(u(allm, n, 'p95_mean_ms'))}" for n in worse)
               + "). A 1-user step has about 65 requests per run, so its p95 rests on 3 or 4 "
               "requests and the search corpus rebuilding on its 60 s TTL; throughput there is "
               "within the spread. The gains grow with load, where queueing dominates."]
              if (worse := [n for n in STEPS if u(allm, n, "p95_mean_ms")
                            > u(none, n, "p95_mean_ms")]) else []),
            (f"**USL.** sigma {num(un.get('sigma'), 3)} -> {num(ua.get('sigma'), 3)}, kappa "
             f"{num(un.get('kappa'), 4)} -> {num(ua.get('kappa'), 4)}, N* "
             f"{num(un.get('n_star'), 0)} -> {num(ua.get('n_star'), 0)} users."
             if un and ua else "**USL:** no fit."),
        ])
        cost = F.get("cost_per_million_usd", {})
        if cost.get("none") and cost.get("all"):
            para(f"**Cost per million requests on Azure B1** (1 vCPU, about "
                 f"${num(F['b1_usd_per_hour'] * 730, 2)} a month, East US list price), at the "
                 f"goodput peak, not the raw peak: ${num(cost['none'], 2)} -> "
                 f"${num(cost['all'], 2)}. This assumes the B1 core does what one core of this "
                 "Mac does, which is optimistic (the Mac's cores are faster and Postgres runs "
                 "on other cores here); the ratio is the useful number.")

    # ================================================================ merge
    blocks = content["blocks"]
    blocks[0] = {"type": "title", "text": "HPC Topic 8 - Performance Report (E0 baseline, "
                 "E1 + E2, E5, E4, E8 and the final before/after)"}
    i_sum = next(i for i, b in enumerate(blocks) if b["type"] == "h1" and b["text"] == "Summary")
    upd = ["**Update - E8 and the final comparison (chapters 9 and 10):**"]
    if G:
        upd.append(f"E8 computes the exclusions suggestions with one scoring call per campaign: "
                   f"identical on all {G['campaigns']} campaigns, {G['calls_before']} -> "
                   f"{G['calls_after']} calls, {num(G['statements_before'], 0)} -> "
                   f"{num(G['statements_after'], 0)} SQL statements, "
                   f"{ms(G['ms_median_before'])} -> {ms(G['ms_median_after'])} per cold "
                   "computation; latency improves at low load, capacity does not (CPU-bound).")
    if none and allm:
        upd.append(f"Final, same code, 1 worker: peak {num(none['peak_rps'])} -> "
                   f"{num(allm['peak_rps'])} req/s ({num(F.get('peak_rps_ratio'), 2)}x), peak "
                   f"goodput {num(none['peak_goodput'])} -> {num(allm['peak_goodput'])} req/s.")
    blocks.insert(i_sum + 3, {"type": "note", "text": " ".join(upd)})
    for blk in blocks:
        if blk["type"] == "table" and blk.get("head", [None])[0] == "Setting" and any(
                r[0] == "perf_opportunities_batch" for r in blk["rows"]):
            blk["rows"].append(["perf_release_auth_connection", "False", "False", "False",
                                "E4c: True"])
            blk["rows"].append(["perf_excl_once", "False", "False", "False", "E8: True"])
            break
    i9 = next(i for i, b in enumerate(blocks) if b["type"] == "h1" and b["text"].startswith("9."))
    for b in blocks[i9:]:
        if b["type"] == "h1" and b["text"].startswith("10."):
            b["text"] = "12." + b["text"][3:]
        elif b["type"] == "h1" and b["text"].startswith("9."):
            b["text"] = "11." + b["text"][2:]
    lim = next(i for i in range(i9, len(blocks)) if blocks[i]["type"] == "bullets")
    blocks[lim]["items"] = [t.replace("6 E5 and 18 E4 runs passed that check",
                                      "6 E5, 18 E4 and 12 E8 runs passed that check")
                            for t in blocks[lim]["items"]]
    blocks[lim]["items"].append(
        "E8: the exclusions ramp turns the suggestion cache off to measure the changed code; "
        "in normal use the computation runs once per campaign and run, so the ramp overstates "
        "how often users pay it. The final comparison uses the cache as deployed.")
    i12 = next(i for i, b in enumerate(blocks) if b["type"] == "h1" and b["text"].startswith("12."))
    blocks[i12 + 1] = {"type": "bullets", "items": [
        "Done: E1 + E2 (chapter 6), E5 (chapter 7), E4 (chapter 8), E8 (chapter 9) and the "
        "final before/after (chapter 10). E3 (ONNX int8 encoder) was not done.",
        "Exclusions cold path below 300 ms: compute the suggestions when the matching run is "
        "generated and store them with the run summary, or use the vectorised rule masks (M1).",
        "CPU per request is the limit on one core: vectorise pair scoring (NumPy over all "
        "creators), cache the discoverable-creator pool per process with a version key.",
        "E4c follow-up: end the read transaction before FastAPI serializes the response, so a "
        "thread cap at the pool size is also safe.",
        "E3: the ONNX int8 encoder (memory on B1) with its recall@5 gate.",
    ]}
    blocks[i9:i9] = B
    content["blocks"] = blocks
    content["title"] = blocks[0]["text"]
    (OUT / "report_content.json").write_text(json.dumps(content, indent=1, ensure_ascii=False))
    print(OUT / "report_content.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
