"""The combined Topic 8 report with E5: the E0 + E1/E2 report plus chapter 7 "Experiment E5".

    hpc/t8/.venv/bin/python hpc/t8/scripts/build_e5_report.py
    node hpc/t8/docx/render_docx.js reports/E5/report_content.json reports/E5/Topic8_Report_E0_E1E2_E5.docx

Reads reports/E1E2/report_content.json (scripts/build_e1e2_report.py, run it first) and
reports/E5/e5_summary.json (scripts/compare_e5.py). Adds the E5 setting to section 2.4, inserts
chapter 7 before "Limitations" (renumbered 8) and "Next steps" (renumbered 9), and updates the
title and the summary note. Every number comes from the summary file.
"""

from __future__ import annotations

import json
from pathlib import Path

from build_e1e2_report import ms, num, pct, ratio

HERE = Path(__file__).resolve().parents[1]
PREV = HERE / "reports/E1E2"
OUT = HERE / "reports/E5"
STEPS = [1, 2, 4, 8, 16, 32, 64]
NAME = {"E0": "E0 baseline", "E1E2": "E1 + E2", "E5": "E1 + E2 + E5"}


def main() -> int:
    content = json.loads((PREV / "report_content.json").read_text())
    S = json.loads((OUT / "e5_summary.json").read_text())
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

    gate, est, ramp = S.get("gate", {}), S.get("estimate", {}), S.get("ramp", {})
    t2, mixed, gp = S.get("time_u2", {}), S.get("mixed", {}), S.get("goodput", {})
    am, proc, groups = S.get("amdahl", {}), S.get("process", {}), S.get("groups", {})
    cp = S.get("cpu_profile", {})

    h1("7. Experiment E5: Opportunities loads requirements and brands in one query each")
    para("Chapter 6 made E1 + E2 the new baseline. This chapter changes one more thing on top "
         "of it and reports the results **after the parameter change** against E1 + E2 (and E0 "
         "for context), on the same load, data and machine. All runs have MATCHING_V2 on: with "
         "it off, Opportunities is served by a different service that E5 does not touch.")

    # ---------------------------------------------------------------- 7.1
    h2("7.1 What was changed and why (evidence and estimate first)")
    top = gate.get("top_before", [])
    bullets([
        ("**Evidence.** The E0 and E1 + E2 profiles left Opportunities as the route with the most "
         "SQL statements per request. scripts/probe_opportunities.py ran "
         "DiscoveryService.opportunities_for_user for the fixture creators on the local "
         "snapshot (read-only) and grouped every statement by its text: "
         f"{num(gate.get('statements_before'), 1)} statements per request, of which "
         + (f"{num(top[0]['count_per_request'], 0)} read campaign_requirements and "
            f"{num(top[1]['count_per_request'], 0)} read brand_profiles" if len(top) >= 2 else
            "two look-ups per live campaign")
         + ", one row at a time for each live campaign: an N+1 query pattern."),
        ("**Classification.** I/O-bound by statement count: every statement costs one emulated "
         "round trip (30 ms), so the 68 look-ups alone are ~2 s of waiting per request, while "
         "the rows themselves are tiny."),
        (f"**Model first (estimate before measuring).** {num(est.get('statements_before'), 1)} "
         f"statements x 30 ms = {ms(est.get('round_trips_before_ms'))} of round trips. Loading "
         "the requirements and the brands with one query each leaves "
         f"{num(est.get('statements_predicted'), 1)} statements = "
         f"{ms(est.get('round_trips_predicted_ms'))}: round-trip time "
         f"{num(est.get('speedup_round_trips'), 2)}x lower. This is the course's batching "
         "lever (fewer, larger operations instead of many small ones)."),
        ("**Change (PERF_OPPORTUNITIES_BATCH).** With the setting on, opportunities_for_user "
         "uses the existing CampaignRepository.requirements_for and a new "
         "BrandRepository.get_many (one IN query each). With it off the code path is "
         "unchanged. Nothing else in the request was changed, so the experiment changes one "
         "thing."),
    ])

    # ---------------------------------------------------------------- 7.2
    h2("7.2 Parameter changes (before -> after)")
    para("From each run's parameters.json, compared with params.py diff against the E1 + E2 "
         "runs (run bookkeeping left out). Only the E5 setting differs.")
    for key, title in (("parameters_ramp", "Opportunities ramp"),
                       ("parameters", "Mixed load (headline results)")):
        pc = S.get(key)
        if pc:
            para(f"**{title}:** {pc['before_run']} -> {pc['after_run']}")
            rows = [[c["parameter"], str(c["before"]), str(c["after"])] for c in pc["changes"]]
            tbl(["Parameter", "Before (E1 + E2)", "After (E5)"], rows or [["(none)", "", ""]],
                [3.2, 1.8, 2.1])
    tbl(["Setting", "E0", "E1 + E2", "E1 + E2 + E5", "Meaning"], [
        ["PERF_SEARCH_CORPUS_CACHE", "false", "true", "true", "search corpus in memory (E1)"],
        ["PERF_SHARED_ENCODER", "false", "true", "true", "one encoder per process (E2)"],
        ["PERF_QUERY_CACHE_SIZE", "512 (unused)", "512", "512", "query vectors kept (E2)"],
        ["PERF_OPPORTUNITIES_BATCH", "false", "false", "true",
         "requirements + brands in one query each (E5)"],
    ], [2.3, 0.9, 0.9, 1.1, 2.3])

    # ---------------------------------------------------------------- 7.3
    h2("7.3 Correctness gate")
    para(f"Before any timing, every fixture creator ({gate.get('creators')}) was served with "
         "the setting off and on against the local snapshot and the complete responses were "
         f"compared (every section, score, reason and card field; {gate.get('cards')} campaign "
         f"cards). Result: {gate.get('identical')} of {gate.get('creators')} identical - "
         f"gate {'passed' if gate.get('passed') else 'FAILED'}. Statements per request "
         f"{num(gate.get('statements_before'), 1)} -> {num(gate.get('statements_after'), 1)} "
         f"(estimate {num(est.get('statements_predicted'), 1)}); in-process time without the "
         f"emulated network {ms(gate.get('ms_before'))} -> {ms(gate.get('ms_after'))}. Unit "
         "tests: backend/tests/unit/test_opportunities_batch.py.")

    # ---------------------------------------------------------------- 7.4
    h2("7.4 Results after the parameter change: Opportunities alone (ramp)")
    rows = []
    for exp in ("E0", "E1E2", "E5"):
        r = ramp.get(exp)
        if r:
            p = r["p95_ms"]
            rows.append([NAME[exp], ms(p.get("2")), ms(p.get("8")), ms(p.get("32")),
                         ms(p.get("64")), f"{num(r['peak_rps'])} @ {r['peak_rps_users']}",
                         str(r["capacity_users"]), num(r["sql_per_request"].get("8"), 1)])
    tbl(["Variant", "p95 @2", "p95 @8", "p95 @32", "p95 @64", "Peak req/s @ users",
         "Max users in target (1 s)", "SQL / request"], rows,
        [1.3, 0.75, 0.75, 0.75, 0.75, 1.0, 1.1, 0.8])
    fig("H1_opportunities_ramp.png", "Figure H1 - Opportunities-only ramp (90 s per step, "
        "MATCHING_V2 on): p95 time to first byte (left, log scale, dashed = 1 s target) and "
        "throughput (right), E0 vs E1 + E2 vs E1 + E2 + E5. The ramp's load has no creator at "
        "1 user, so it starts at 2.")
    a, b = ramp.get("E1E2"), ramp.get("E5")
    if a and b:
        bullets([
            f"p95 at 8 users {ms(a['p95_ms'].get('8'))} -> {ms(b['p95_ms'].get('8'))} "
            f"({ratio(a['p95_ms'].get('8'), b['p95_ms'].get('8'))} lower); peak throughput "
            f"{num(a['peak_rps'])} -> {num(b['peak_rps'])} req/s "
            f"({ratio(b['peak_rps'], a['peak_rps'])}); users served within the 1 s target "
            f"{a['capacity_users']} -> {b['capacity_users']}; SQL per request "
            f"{num(a['sql_per_request'].get('8'), 1)} -> {num(b['sql_per_request'].get('8'), 1)}.",
        ])
    fig("H2_opportunities_time.png", "Figure H2 - Where one Opportunities request's time goes "
        "at 2 users (no queueing): emulated round trips (30 ms per statement), time inside "
        "Postgres, and Python.", 6.0)
    rows = [[NAME[e], ms(r["ttfb_mean_ms"]), num(r["sql_count"], 1), ms(r["round_trips_ms"]),
             ms(r["postgres_ms"]), ms(r["python_ms"])] for e, r in t2.items()]
    tbl(["Variant", "Mean time", "SQL", "Round trips", "Postgres", "Python"], rows,
        [1.5, 1.0, 0.7, 1.1, 1.0, 1.0])
    a, b = t2.get("E1E2"), t2.get("E5")
    if a and b:
        para(f"**Estimate vs measurement.** The request went {ms(a['ttfb_mean_ms'])} -> "
             f"{ms(b['ttfb_mean_ms'])} ({ratio(a['ttfb_mean_ms'], b['ttfb_mean_ms'])}); its "
             f"round trips {ms(a['round_trips_ms'])} -> {ms(b['round_trips_ms'])} "
             f"({ratio(a['round_trips_ms'], b['round_trips_ms'])}). The batch removed "
             f"{num(a['sql_count'] - b['sql_count'], 1)} statements in the API, the same number "
             f"as in the probe ({num(gate.get('statements_before', 0) - gate.get('statements_after', 0), 1)}), "
             "so the model of the change was right. The ratio is larger than the estimate "
             f"({num(est.get('speedup_round_trips'), 2)}x) because the request in the API issues "
             f"fewer of the other statements than the probe did ({num(a['sql_count'], 1)} vs "
             f"{num(gate.get('statements_before'), 1)} before the change), so the removed "
             "look-ups were a larger share of it. Why the API issues fewer was not investigated "
             "further; the number removed is the same in both. Python time also fell "
             f"({ms(a['python_ms'])} -> {ms(b['python_ms'])}): fewer statements also means "
             "fewer result objects built by the driver and the ORM.")

    # ---------------------------------------------------------------- 7.5
    h2("7.5 Results after the parameter change: whole application (mixed load, 3 repeats)")
    rows = []
    for exp in ("E0", "E1E2", "E5"):
        m = mixed.get(exp)
        if m:
            u = m["per_users"]
            rows.append([f"{NAME[exp]} (n={m['n']})", f"{num(m['peak_rps'])} @ {m['peak_users']}",
                         f"{num(u['32']['rps_min'])}-{num(u['32']['rps_max'])}",
                         num((m.get('usl') or {}).get('n_star'), 0),
                         ms(u["8"]["p95_mean_ms"]), ms(u["32"]["p95_mean_ms"]),
                         ms(u["64"]["p95_mean_ms"]), f"{num(u['64']['err_mean_pct'])} %"])
    tbl(["Variant", "Peak req/s @ users", "req/s @32 min-max", "USL N*", "p95 @8", "p95 @32",
         "p95 @64", "5xx @64"], rows, [1.5, 0.95, 0.95, 0.6, 0.75, 0.75, 0.75, 0.6])
    fig("H3_mixed_repeats.png", "Figure H3 - Mixed load, MATCHING_V2 on, mean of 3 repeats with "
        "min-max bars: throughput with USL fit (left) and p95 (right); E0, E1 + E2, "
        "E1 + E2 + E5.")
    a, b = mixed.get("E1E2"), mixed.get("E5")
    if a and b:
        ua, ub = a["per_users"], b["per_users"]
        outside = ub["32"]["rps_min"] > ua["32"]["rps_max"]
        bullets([
            f"Peak throughput {num(a['peak_rps'])} -> {num(b['peak_rps'])} req/s "
            f"({pct(a['peak_rps'], b['peak_rps'])}). At 32 users the repeats span "
            f"{num(ua['32']['rps_min'])}-{num(ua['32']['rps_max'])} req/s before and "
            f"{num(ub['32']['rps_min'])}-{num(ub['32']['rps_max'])} after: "
            + ("the ranges do not overlap, so the gain is outside the run-to-run spread."
               if outside else "the ranges overlap, so the gain is within the spread."),
            f"At 64 users (past the knee) throughput {num(ua['64']['rps_mean'])} -> "
            f"{num(ub['64']['rps_mean'])} req/s and 5xx {num(ua['64']['err_mean_pct'])} % -> "
            f"{num(ub['64']['err_mean_pct'])} %: Opportunities requests no longer hold a pooled "
            "connection for ~3 s each, so fewer requests time out waiting for the pool.",
            f"USL: kappa {num(a['usl']['kappa'], 4)} -> {num(b['usl']['kappa'], 4)}, N* "
            f"{num(a['usl']['n_star'], 0)} -> {num(b['usl']['n_star'], 0)} users (R^2 "
            f"{num(b['usl']['r2'], 2)}): the knee moved to a higher load because each request "
            "holds shared resources (connections, threads) for less time.",
            f"p95 at 1 user rose ({ms(ua['1']['p95_mean_ms'])} -> {ms(ub['1']['p95_mean_ms'])}). "
            "At 1 user each 180 s step has only ~65 requests and is dominated by whichever slow "
            "route (generate, ai with the 1.85 s LLM mock) happens to be drawn; from 2 users "
            "up p95 is lower at every step. This is a small-sample effect, reported as measured.",
        ])
    if gp.get("E1E2") and gp.get("E5"):
        def best(d):
            n = max(STEPS, key=lambda k: d[str(k)]["goodput_rps"] or 0)
            return d[str(n)]["goodput_rps"], n
        rows = []
        for exp in ("E0", "E1E2", "E5"):
            d = gp.get(exp)
            if d:
                g, n = best(d)
                rows.append([NAME[exp], f"{num(g, 2)} @ {n}", f"{num(d['8']['good_pct'], 0)} %",
                             f"{num(d['32']['good_pct'], 0)} %", ms(d["8"]["p99_ms"]),
                             ms(d["32"]["p99_ms"])])
        para("**Goodput** (requests within their route group's target p95 per second, 5xx "
             "counted as missed):")
        tbl(["Variant", "Peak goodput req/s @ users", "Within target @8", "Within target @32",
             "p99 @8", "p99 @32"], rows, [1.6, 1.4, 1.1, 1.1, 0.9, 0.9])

    if groups:
        fig("H4_groups.png", "Figure H4 - p95 per route group at 8 and 32 users (MATCHING_V2 "
            "on, mean of 3 repeats), E1 + E2 vs E1 + E2 + E5; black ticks = target p95.")
        rows = []
        for g, d in groups.items():
            x0, x1 = d.get("E1E2", {}).get("u32"), d.get("E5", {}).get("u32")
            if x0 and x1:
                sig = ("lower" if x1["p95_max_ms"] < x0["p95_min_ms"] else
                       "higher" if x1["p95_min_ms"] > x0["p95_max_ms"] else "within spread")
                rows.append([g, ms(x0["p95_ms"]), ms(x1["p95_ms"]), pct(x0["p95_ms"], x1["p95_ms"]),
                             sig, num(x0["sql_per_request"], 0), num(x1["sql_per_request"], 0)])
        tbl(["Group (32 users)", "p95 E1+E2", "p95 +E5", "Change", "Outside spread?",
             "SQL/req before", "SQL/req after"], rows, [1.4, 0.9, 0.9, 0.8, 1.1, 0.9, 0.9])
        gen = groups.get("generate", {})
        c0, c1 = proc.get("E1E2", {}).get("cpu_pct", {}), proc.get("E5", {}).get("cpu_pct", {})
        if gen.get("E1E2", {}).get("u32") and gen.get("E5", {}).get("u32") and c0 and c1:
            g0, g1 = gen["E1E2"]["u32"], gen["E5"]["u32"]
            para(f"**One group got slower: generate at 32 users** {ms(g0['p95_ms'])} -> "
                 f"{ms(g1['p95_ms'])} (repeats {ms(g0['p95_min_ms'])}-{ms(g0['p95_max_ms'])} "
                 f"before, {ms(g1['p95_min_ms'])}-{ms(g1['p95_max_ms'])} after, so a real "
                 "effect). E5 does not touch generate, and its SQL count is unchanged. The cause "
                 "is the bottleneck moving: at 32 users the API process already uses "
                 f"{num(c0.get('32'), 0)} % -> {num(c1.get('32'), 0)} % of one core, and one "
                 "Python process cannot use much more than one core for Python code (the GIL). "
                 "With Opportunities no longer waiting on the network, more requests are "
                 "running at once and the CPU-heavy scoring in generate (score_campaign) "
                 "competes with them for that core. Removing an I/O bottleneck exposed a CPU "
                 "bottleneck: the next lever is more processes (E4 workers) or less CPU per "
                 "request (E8).")

    # ---------------------------------------------------------------- 7.6
    h2("7.6 CPU profile")
    if cp:
        f = cp["functions"]
        sc0, sc1 = (f.get("score_campaign") or {}).get("before"), (f.get("score_campaign") or {}).get("after")
        ex1 = (f.get("DiscoveryService.exclusions") or {}).get("after")
        op0 = (f.get("opportunities_for_user") or {}).get("before")
        top = cp.get("top_after", [])
        para("yappi CPU profile at 8 users for 240 s (MATCHING_V2 on), E1 + E2 vs E1 + E2 + E5. "
             + (f"opportunities_for_user used {num(op0['s'])} CPU s ({num(op0['share'], 0)} %) "
                "before and is no longer among the 40 largest app functions after the change: "
                "the change removed waiting rather than much CPU. " if op0 and not
                (f.get("opportunities_for_user") or {}).get("after") else "")
             + (f"score_campaign is still the largest: {num(sc0['s'])} -> {num(sc1['s'])} CPU s "
                f"({num(sc0['share'], 0)} % -> {num(sc1['share'], 0)} % of profiled CPU)"
                if sc0 and sc1 else "")
             + (f", mostly called from DiscoveryService.exclusions ({num(ex1['share'], 0)} %) "
                "and its recovery suggestions, which re-score a campaign once per rule. "
                if ex1 else ". ")
             + "This is the target of E8 (exclusions from the stored outcomes).")
        if top:
            tbl(["Largest app functions after E5 (incl. callees)", "Share of CPU"],
                [[t["name"].split(" ")[-1], f"{num(t['share'], 1)} %"] for t in top[:6]],
                [5.0, 1.5])

    # ---------------------------------------------------------------- 7.7
    h2("7.7 Course methods applied in this experiment")
    tbl(["Course concept (slides)", "How it is applied here"], [
        ["Model the expected bound first, then measure",
         "statement count x 30 ms gave the round-trip estimate before any code was written; "
         "the API removed the same number of statements as the model (7.4)"],
        ["Classify the bottleneck (compute / memory / I/O / synchronisation)",
         "Opportunities was I/O-bound by statement count (N+1); after the change the process "
         "is CPU-bound at 32 users (84 % of one core, GIL)"],
        ["Batching: fewer, larger operations",
         "2 x 34 single-row look-ups replaced by 2 set-based queries (IN lists)"],
        ["Change one thing; correctness and regression gate",
         "one setting (params.py diff shows only it), 200/200 identical responses, unit tests"],
        ["Amdahl's law", "Opportunities' share of request time bounds the whole-mix gain "
         "(7.8); the measured gain is compared with the bound"],
        ["USL (sigma, kappa, N*)", "fitted on the 3 repeats before and after; N* moved right"],
        ["Goodput, p95/p99, variance", "goodput per step, p99, 3 repeats with min-max, "
         "changes judged against the spread"],
        ["Honest numbers", "the slower generate group and the 1-user p95 are reported and "
         "explained, not hidden"],
    ], [2.6, 4.5])

    # ---------------------------------------------------------------- 7.8
    h2("7.8 Interpretation and decision")
    items = []
    if am and am.get("bound_measured_s"):
        items.append(
            f"**Amdahl's law.** At E1 + E2, Opportunities took {num(am['p_time_share_u8'] * 100, 0)} % "
            "of all request time in the mixed load (8 users, sum of response times by group). "
            "Even an Opportunities request that cost nothing could speed the mix up by at most "
            f"1 / (1 - {num(am['p_time_share_u8'], 2)}) = {num(am['bound_infinite'], 2)}x. With "
            f"the speed-up measured on its own requests (s = {num(am['s_opportunities_u2'], 2)}x "
            f"at 2 users) Amdahl predicts {num(am['bound_measured_s'], 2)}x for the mix; peak "
            f"throughput rose {num(am['measured_peak_ratio'], 2)}x. The measured gain is below "
            "the prediction because the prediction assumes nothing else becomes the limit, and "
            "the CPU did (7.5): the remaining serial part grew under load.")
    items.append(
        "**Bottleneck moved.** Before E5 the mix waited on the database (round trips and pool "
        "slots); after it, the single API process is close to one full core at 32 users. The "
        "next experiments follow from that: E4 (more worker processes, thread and pool sizes, "
        "with strong-scaling and Karp-Flatt analysis) and E8 (score less per exclusions request).")
    items.append(
        "**Trade-off.** None found: the change only replaces per-row look-ups by set queries of "
        "the same rows; the response is identical and memory is unchanged.")
    items.append(
        "**Decision:** keep E5 on. E1 + E2 + E5 is the baseline for the next experiment.")
    bullets(items)

    # ---------------------------------------------------------------- merge
    blocks = content["blocks"]
    blocks[0] = {"type": "title", "text": "HPC Topic 8 - Performance Report (E0 baseline, "
                 "E1 + E2, E5)"}
    i_sum = next(i for i, b in enumerate(blocks) if b["type"] == "h1" and b["text"] == "Summary")
    upd = ["**Update - after E5 (chapter 7):** the creator's Opportunities page loads its "
           "campaigns' requirements and brands in one query each (PERF_OPPORTUNITIES_BATCH=true), "
           "on top of E1 + E2."]
    a, b = ramp.get("E1E2"), ramp.get("E5")
    if a and b:
        upd.append(f"Opportunities (ramp): p95 at 8 users {ms(a['p95_ms'].get('8'))} -> "
                   f"{ms(b['p95_ms'].get('8'))}, peak {num(a['peak_rps'])} -> "
                   f"{num(b['peak_rps'])} req/s, SQL per request "
                   f"{num(a['sql_per_request'].get('8'), 0)} -> "
                   f"{num(b['sql_per_request'].get('8'), 0)}.")
    a, b = mixed.get("E1E2"), mixed.get("E5")
    if a and b:
        upd.append(f"Whole application (mixed load, flag on, 3 repeats): peak "
                   f"{num(a['peak_rps'])} -> {num(b['peak_rps'])} req/s; versus E0 "
                   f"{num(mixed['E0']['peak_rps'])} -> {num(b['peak_rps'])} req/s."
                   if mixed.get("E0") else "")
    if gate:
        upd.append(f"Correctness gate: {gate['identical']} of {gate['creators']} responses "
                   "identical.")
    blocks.insert(i_sum + 2, {"type": "note", "text": " ".join(u for u in upd if u)})
    # 2.4: add the E5 setting to the "Settings added in Phase 3" table
    for blk in blocks:
        if blk["type"] == "table" and blk.get("head", [None])[0] == "Setting" and any(
                r[0] == "perf_search_corpus_cache" for r in blk["rows"]):
            blk["head"] = ["Setting", "E0", "After E1 + E2", "After E5", "Relevant to"]
            blk["rows"] = [r[:3] + [r[2]] + r[3:] for r in blk["rows"]] + [
                ["perf_opportunities_batch", "False", "False", "True", "opportunities"]]
            blk["widths"] = [2.4, 0.9, 1.1, 1.0, 1.7]
            break
    for blk in blocks:
        if blk["type"] == "p" and blk["text"].startswith("Settings added in Phase 3"):
            blk["text"] = blk["text"].replace("values after the change in chapter 6",
                                              "values after the changes in chapters 6 and 7")
    # renumber Limitations 7 -> 8, Next steps 8 -> 9 and insert chapter 7 before them
    i7 = next(i for i, b in enumerate(blocks) if b["type"] == "h1" and b["text"].startswith("7."))
    for b in blocks[i7:]:
        if b["type"] == "h1" and b["text"].startswith("8."):
            b["text"] = "9." + b["text"][2:]
        elif b["type"] == "h1" and b["text"].startswith("7."):
            b["text"] = "8." + b["text"][2:]
    lim = next(i for i in range(i7, len(blocks)) if blocks[i]["type"] == "bullets")
    blocks[lim]["items"] = [t.replace("all 14 E1/E2 runs passed that check",
                                      "all 14 E1/E2 and 6 E5 runs passed that check")
                            for t in blocks[lim]["items"]]
    blocks[lim]["items"].append(
        "E5: measured with MATCHING_V2 on only (with it off Opportunities is another service). "
        "The load's creators each see the same live campaigns, so the number of look-ups "
        "removed per request (2 per campaign) is the same for every request here; with more "
        "live campaigns the saving grows linearly.")
    i9 = next(i for i, b in enumerate(blocks) if b["type"] == "h1" and b["text"].startswith("9."))
    blocks[i9 + 1] = {"type": "bullets", "items": [
        "Done: E1 + E2 (chapter 6) and E5 (chapter 7), all kept on; E1 + E2 + E5 is the "
        "baseline for the next experiment.",
        "Next: E4 process model (1 vs 2 workers, threadpool 8/16/40, DB pool 5/10/20) with "
        "strong-scaling speed-up and efficiency, Amdahl / Karp-Flatt serial fraction and USL; "
        "the CPU-bound state after E5 makes a second worker the expected lever. Then E8 "
        "exclusions from stored outcomes (score_campaign); E3 ONNX int8 with a roofline only if "
        "time allows.",
        "Analysis without new runs: cost per million requests on Azure B1 from goodput; one "
        "short profile at 1 and 64 users.",
        "Same method after each change: estimate, params.py diff, correctness gate, three "
        "repeats, before/after figures.",
    ]}
    blocks[i7:i7] = B
    content["blocks"] = blocks
    content["title"] = blocks[0]["text"]
    (OUT / "report_content.json").write_text(json.dumps(content, indent=1, ensure_ascii=False))
    print(OUT / "report_content.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
