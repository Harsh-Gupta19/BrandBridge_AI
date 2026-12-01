"""E5 (Opportunities: requirements and brands in one query each) against the E1 + E2 baseline,
MATCHING_V2 on (E5 only changes that path).

    hpc/t8/.venv/bin/python hpc/t8/scripts/compare_e5.py [--out reports/E5]

Reads only valid runs, results.csv, requests.jsonl, profiles/ and parameters.json, plus the gate
files reports/E5/probe_batch_{false,true}.json (scripts/probe_opportunities.py). Writes
<out>/e5_summary.json and figures:
  H1_opportunities_ramp.png  Opportunities-only ramp: p95 and req/s vs users, E0 / E1+E2 / +E5
  H2_opportunities_time.png  one Opportunities request at 2 users (the ramp has no 1-user creator): round trips, Postgres, Python
  H3_mixed_repeats.png       mixed load, 3 repeats: throughput (+ USL) and p95, E0 / E1+E2 / +E5
  H4_groups.png              p95 per route group at 8 and 32 users, E1+E2 vs +E5
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "scripts"))
from compare_e1e2 import (STEPS, clean, goodput, parameter_changes, pick, series,  # noqa: E402
                          valid_runs, yappi_top)

from analyze import _steps, group_of  # noqa: E402
from report import TARGET_P95_MS, fit_usl, usl  # noqa: E402

VAR = {"E0": ("E0 baseline", "#7a7a7a", "o"), "E1E2": ("E1 + E2 (baseline for E5)", "#d1495b", "D"),
       "E5": ("E1 + E2 + E5", "#264653", "s")}
ROUTE = "/creators/me/opportunities"
DELAY_MS = 30.0


def route_lines(run: Path, meta: dict, users: int, route: str = ROUTE) -> list[dict]:
    win = [(a, b) for label, n, a, b in _steps(run, meta) if label == f"u{users}"]
    if not win:
        return []
    a, b = win[0]
    out = []
    for line in (run / "requests.jsonl").open():
        try:
            q = json.loads(line)
        except ValueError:
            continue
        if q.get("route") == route and a <= q.get("ts", 0) < b and q.get("status") == 200:
            out.append(q)
    return out


def time_share(run: Path, meta: dict, users: int, group: str) -> float | None:
    """Share of all request time (sum of time to first byte) spent in one route group during
    the step with ``users`` users: Amdahl's p for a change that only speeds up that group."""
    win = [(a, b) for label, n, a, b in _steps(run, meta) if label == f"u{users}"]
    if not win:
        return None
    a, b = win[0]
    tot = part = 0.0
    for line in (run / "requests.jsonl").open():
        try:
            q = json.loads(line)
        except ValueError:
            continue
        if a <= q.get("ts", 0) < b and q.get("route", "").startswith("/"):
            if group_of(q["route"]) == "health":
                continue
            tot += q["ttfb_ms"]
            part += q["ttfb_ms"] if group_of(q["route"]) == group else 0.0
    return part / tot if tot else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="reports/E5")
    a = ap.parse_args()
    out = HERE / a.out
    (out / "figures").mkdir(parents=True, exist_ok=True)
    R = valid_runs()
    df = pd.read_csv(HERE / "results.csv", low_memory=False)
    df = df[df.run_id.isin(R) & df.step.astype(str).str.match(r"^u\d+$")].copy()
    df["users"] = df.step.str[1:].astype(int)
    df["value"] = pd.to_numeric(df.value, errors="coerce")
    x = np.array(STEPS, float)
    S: dict = {}

    # ------------------------------------------------------------- gate (probe)
    pf, pt = out / "probe_batch_false.json", out / "probe_batch_true.json"
    if pf.exists() and pt.exists():
        f, t = json.loads(pf.read_text()), json.loads(pt.read_text())
        ra = json.loads(pf.with_suffix(".responses.json").read_text())
        rb = json.loads(pt.with_suffix(".responses.json").read_text())
        same = sum(1 for k in ra if ra[k] == rb.get(k))
        S["gate"] = {"creators": len(ra), "identical": same, "passed": same == len(ra),
                     "cards": sum(len(v.get("recommended", [])) + len(v.get("worth_a_look", []))
                                  for v in ra.values()),
                     "statements_before": f["statements_warm"]["mean"],
                     "statements_after": t["statements_warm"]["mean"],
                     "ms_before": f["ms_warm_median"], "ms_after": t["ms_warm_median"],
                     "top_before": f["top_statements_warm"][:4]}
        n0, n1 = S["gate"]["statements_before"], S["gate"]["statements_after"]
        S["estimate"] = {"statements_before": n0, "statements_predicted": n0 - 68 + 2,
                         "round_trips_before_ms": n0 * DELAY_MS,
                         "round_trips_predicted_ms": (n0 - 68 + 2) * DELAY_MS,
                         "speedup_round_trips": n0 / (n0 - 68 + 2)}

    # ------------------------------------------------------------- H1 opportunities ramp
    S["ramp"] = {}
    target = TARGET_P95_MS["opportunities"]
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.3))
    for exp in ("E0", "E1E2", "E5"):
        ids = pick(R, exp, "ramp", "true", tags="opportunities")
        if not ids:
            continue
        rid = ids[-1]
        p95, rps = series(df, rid, "opportunities", "p95"), series(df, rid, "opportunities", "rps")
        err = series(df, rid, "opportunities", "errors_5xx_pct")
        sql = series(df, rid, "opportunities", "sql_per_request")
        cap = max([n for n in STEPS if pd.notna(p95.get(n)) and p95[n] < target
                   and (pd.isna(err.get(n)) or err[n] < 1)], default=0)
        S["ramp"][exp] = {"run": rid, "capacity_users": cap, "peak_rps": float(np.nanmax(rps)),
                          "peak_rps_users": int(rps.idxmax()), "p95_ms": dict(p95.items()),
                          "rps": dict(rps.items()), "err_pct": dict(err.items()),
                          "sql_per_request": dict(sql.items())}
        name, col, mk = VAR[exp]
        ax[0].plot(x, p95 / 1000, marker=mk, color=col, label=name)
        ax[1].plot(x, rps, marker=mk, color=col, label=name)
    ax[0].axhline(target / 1000, color="#555", ls="--", lw=1, label=f"target {target} ms")
    ax[0].set(title="GET /creators/me/opportunities ramp - p95", ylabel="s (log)", yscale="log")
    ax[1].set(title="GET /creators/me/opportunities ramp - throughput", ylabel="req/s")
    for a_ in ax:
        a_.set(xlabel="users")
        a_.set_xscale("log", base=2)
        a_.set_xticks(STEPS, [str(s) for s in STEPS])
        a_.grid(alpha=.3)
        a_.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "figures" / "H1_opportunities_ramp.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------- H2 one request at 1 user
    S["time_u2"] = {}
    for exp in ("E0", "E1E2", "E5"):
        ids = pick(R, exp, "ramp", "true", tags="opportunities")
        if not ids:
            continue
        rid = ids[-1]
        q = route_lines(HERE / "runs" / rid, R[rid], 2)
        if not q:
            continue
        ttfb = np.mean([r["ttfb_ms"] for r in q])
        n = np.mean([r["sql_count"] for r in q])
        sql_ms = np.mean([r["sql_ms"] for r in q])
        trips = n * DELAY_MS
        # sql_ms is time inside the driver/Postgres; the 30 ms emulated delay is outside it
        S["time_u2"][exp] = {"n": len(q), "ttfb_mean_ms": ttfb,
                             "ttfb_p50_ms": float(np.median([r["ttfb_ms"] for r in q])),
                             "sql_count": n, "round_trips_ms": trips, "postgres_ms": sql_ms,
                             "python_ms": max(ttfb - trips - sql_ms, 0.0)}
    if S["time_u2"]:
        fig, axb = plt.subplots(figsize=(9, 2.8))
        rows = list(S["time_u2"].items())[::-1]
        left = np.zeros(len(rows))
        for key, name, col in (("round_trips_ms", "round trips (30 ms x statements)", "#e76f51"),
                               ("postgres_ms", "inside Postgres", "#2a9d8f"),
                               ("python_ms", "Python", "#264653")):
            vals = np.array([r[key] for _, r in rows])
            axb.barh([VAR[e][0] for e, _ in rows], vals, left=left, color=col, label=name)
            left += vals
        axb.set(title="One Opportunities request at 2 users (mean, MATCHING_V2 on)", xlabel="ms",
                xlim=(0, left.max() * 1.2))
        axb.legend(fontsize=8, loc="lower right")
        fig.tight_layout()
        fig.savefig(out / "figures" / "H2_opportunities_time.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- H3 mixed repeats
    S["mixed"], S["goodput"] = {}, {}
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.6))
    for exp in ("E0", "E1E2", "E5"):
        ids = sorted(pick(R, exp, "mixed", "true"))
        if not ids:
            continue
        rps = np.array([series(df, r, "*", "rps").to_numpy() for r in ids])
        p95 = np.array([series(df, r, "*", "p95").to_numpy() for r in ids])
        err = np.array([series(df, r, "*", "errors_5xx_pct").to_numpy() for r in ids])
        m_rps, m_p95 = np.nanmean(rps, 0), np.nanmean(p95, 0)
        fit = fit_usl(x, m_rps)
        gp = [goodput(HERE / "runs" / r, R[r]) for r in ids]
        S["goodput"][exp] = {str(n): {
            k: float(np.mean([g[n][k] for g in gp if g.get(n) and g[n][k] is not None]))
            for k in ("rps", "goodput_rps", "good_pct", "p99_ms")} for n in STEPS}
        shares = {str(n): float(np.mean([s for s in (time_share(HERE / "runs" / r, R[r], n,
                                                                  "opportunities") for r in ids)
                                         if s is not None])) for n in (1, 8, 32)}
        S["mixed"][exp] = {
            "runs": ids, "n": len(ids), "usl": fit, "opportunities_time_share": shares,
            "peak_rps": float(np.nanmax(m_rps)), "peak_users": STEPS[int(np.nanargmax(m_rps))],
            "per_users": {str(n): {"rps_mean": m_rps[i], "rps_min": np.nanmin(rps[:, i]),
                                   "rps_max": np.nanmax(rps[:, i]), "p95_mean_ms": m_p95[i],
                                   "p95_min_ms": np.nanmin(p95[:, i]),
                                   "p95_max_ms": np.nanmax(p95[:, i]),
                                   "err_mean_pct": np.nanmean(err[:, i])}
                          for i, n in enumerate(STEPS)}}
        name, col, mk = VAR[exp]
        lab = f"{name} (n={len(ids)})"
        ax[0].errorbar(x, m_rps, yerr=[m_rps - np.nanmin(rps, 0), np.nanmax(rps, 0) - m_rps],
                       fmt=mk, color=col, capsize=3, label=lab)
        if fit:
            xs = np.linspace(1, 64, 200)
            ax[0].plot(xs, usl(xs, fit["lambda"], fit["sigma"], fit["kappa"]), color=col, alpha=.6)
        ax[1].errorbar(x, m_p95 / 1000, yerr=[(m_p95 - np.nanmin(p95, 0)) / 1000,
                                              (np.nanmax(p95, 0) - m_p95) / 1000],
                       fmt=mk, ls="-", color=col, capsize=3, label=lab)
    ax[0].set(title="Mixed load, MATCHING_V2 on: throughput (mean, min-max; lines = USL)",
              xlabel="users", ylabel="req/s")
    ax[1].set(title="Mixed load, MATCHING_V2 on: p95, all routes", xlabel="users",
              ylabel="s (log)", yscale="log")
    for a_ in ax:
        a_.set_xscale("log", base=2)
        a_.set_xticks(STEPS, [str(s) for s in STEPS])
        a_.grid(alpha=.3)
        a_.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "figures" / "H3_mixed_repeats.png", dpi=140)
    plt.close(fig)

    # Amdahl: Opportunities' share of request time at E1 + E2, and the speed-up of its own
    # requests measured on the ramp, bound the whole mix.
    if "E1E2" in S["mixed"] and "E5" in S["mixed"] and "E1E2" in S["ramp"] and "E5" in S["ramp"]:
        p = S["mixed"]["E1E2"]["opportunities_time_share"]["8"]
        r0, r1 = S["ramp"]["E1E2"]["p95_ms"], S["ramp"]["E5"]["p95_ms"]
        s_local = (S["time_u2"]["E1E2"]["ttfb_mean_ms"] / S["time_u2"]["E5"]["ttfb_mean_ms"]
                   if "E5" in S["time_u2"] and "E1E2" in S["time_u2"] else None)
        S["amdahl"] = {"p_time_share_u8": p, "s_opportunities_u2": s_local,
                       "bound_infinite": 1 / (1 - p) if p < 1 else None,
                       "bound_measured_s": 1 / ((1 - p) + p / s_local) if s_local else None,
                       "ramp_p95_ratio_u8": (r0.get(8) / r1.get(8)) if r1.get(8) else None,
                       "measured_peak_ratio": S["mixed"]["E5"]["peak_rps"]
                       / S["mixed"]["E1E2"]["peak_rps"],
                       "measured_rps_ratio_u32": S["mixed"]["E5"]["per_users"]["32"]["rps_mean"]
                       / S["mixed"]["E1E2"]["per_users"]["32"]["rps_mean"]}

    # process CPU (% of one core) and busy threads per step, mean of the repeats
    S["process"] = {}
    for exp in ("E1E2", "E5"):
        ids = S["mixed"].get(exp, {}).get("runs", [])
        cpu = df[df.run_id.isin(ids) & (df.group == "process") & (df.metric == "cpu_pct_mean")]
        thr = df[df.run_id.isin(ids) & (df.group == "*") & (df.metric == "threads_busy_mean")]
        S["process"][exp] = {"cpu_pct": cpu.groupby("users").value.mean().to_dict(),
                             "threads_busy": thr.groupby("users").value.mean().to_dict()}

    # ------------------------------------------------------------- H4 groups
    S["groups"] = {}
    groups = [g for g in TARGET_P95_MS if g not in ("health", "other")]
    for exp in ("E1E2", "E5"):
        ids = sorted(pick(R, exp, "mixed", "true"))
        for g in groups:
            for n in (8, 32):
                vals = [v for v in (series(df, r, g, "p95").get(n) for r in ids) if pd.notna(v)]
                sqls = [v for v in (series(df, r, g, "sql_per_request").get(n) for r in ids)
                        if pd.notna(v)]
                if vals:
                    S["groups"].setdefault(g, {}).setdefault(exp, {})[f"u{n}"] = {
                        "p95_ms": float(np.mean(vals)), "p95_min_ms": float(min(vals)),
                        "p95_max_ms": float(max(vals)),
                        "sql_per_request": float(np.mean(sqls)) if sqls else None}
    shown = [g for g in groups if {"E1E2", "E5"} <= set(S["groups"].get(g, {}))]
    if shown:
        fig, axg = plt.subplots(1, 2, figsize=(13, 4.4), sharey=True)
        w = 0.38
        for k, n in enumerate((8, 32)):
            pos = np.arange(len(shown))
            for i, exp in enumerate(("E1E2", "E5")):
                vals = [S["groups"][g][exp].get(f"u{n}", {}).get("p95_ms", np.nan) / 1000
                        for g in shown]
                axg[k].bar(pos + (i - .5) * w, vals, w, color=VAR[exp][1], label=VAR[exp][0])
            axg[k].scatter(pos, [TARGET_P95_MS[g] / 1000 for g in shown], marker="_", s=300,
                           color="black", label="target p95", zorder=3)
            axg[k].set_xticks(pos, shown, rotation=30, fontsize=8)
            axg[k].set(title=f"p95 by route group at {n} users (MATCHING_V2 on, mean of 3)",
                       yscale="log")
            axg[k].grid(axis="y", alpha=.3)
        axg[0].set_ylabel("s (log)")
        axg[0].legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out / "figures" / "H4_groups.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- CPU profile
    before = pick(R, "E1E2", "soak", "true", variant="prof_cpu")
    after = pick(R, "E5", "soak", "true", variant="prof_cpu")
    if before and after:
        tb, ta = yappi_top(HERE / "runs" / before[-1]), yappi_top(HERE / "runs" / after[-1])

        def share(rows, key):
            r = next((r_ for r_ in rows if r_["name"].split(" ")[-1].endswith(key)), None)
            return {"share": r["share"], "s": r["ttot"], "calls": r["ncall"]} if r else None
        keys = ["opportunities_for_user", "score_campaign", "DiscoveryService.exclusions",
                "SearchService.search", "CampaignRepository.get_requirements",
                "BrandRepository.get", "BrandRepository.get_many"]
        S["cpu_profile"] = {"before": before[-1], "after": after[-1],
                            "functions": {k: {"before": share(tb, k), "after": share(ta, k)}
                                          for k in keys},
                            "top_after": ta[:8]}

    # ------------------------------------------------------------- parameters
    b, c = pick(R, "E1E2", "mixed", "true"), pick(R, "E5", "mixed", "true")
    if b and c:
        before, after = sorted(b)[-1], sorted(c)[-1]
        S["parameters"] = {"before_run": before, "after_run": after,
                           "changes": parameter_changes(before, after)}
    b, c = pick(R, "E1E2", "ramp", "true", tags="opportunities"), pick(
        R, "E5", "ramp", "true", tags="opportunities")
    if b and c:
        S["parameters_ramp"] = {"before_run": b[-1], "after_run": c[-1],
                                "changes": parameter_changes(b[-1], c[-1])}
    S["runs_used"] = sorted({*S.get("mixed", {}).get("E1E2", {}).get("runs", []),
                             *S.get("mixed", {}).get("E5", {}).get("runs", []),
                             *(v["run"] for v in S["ramp"].values())})
    (out / "e5_summary.json").write_text(json.dumps(clean(S), indent=2, default=str))
    print(f"wrote {out / 'e5_summary.json'}; {len(S['runs_used'])} runs used")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
